package services

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"github.com/Knetic/govaluate"
	httpclient "github.com/ThingsPanel/modbus-protocol-plugin/http_client"
	"github.com/ThingsPanel/modbus-protocol-plugin/modbus"
	"github.com/ThingsPanel/modbus-protocol-plugin/mqtt"
	tpconfig "github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
	"github.com/sirupsen/logrus"
	"io"
	"math"
	"net"
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

// StartDirect refreshes the authorized projection; removed devices lose all workers.
func StartDirect(ctx context.Context) {
	go func() {
		var cancel context.CancelFunc
		var previous string
		var targets directTargetGates
		defer func() {
			if cancel != nil {
				cancel()
			}
		}()
		tick := time.NewTicker(10 * time.Second)
		defer tick.Stop()
		for {
			devices, err := httpclient.DirectDevicesContext(ctx)
			encoded, _ := json.Marshal(devices)
			changed, next := directProjectionChange(previous, string(encoded), err)
			if !changed {
				select {
				case <-ctx.Done():
					if cancel != nil {
						cancel()
					}
					return
				case <-tick.C:
					continue
				}
			}
			previous = next
			if cancel != nil {
				cancel()
				cancel = nil
			}
			if err == nil {
				var child context.Context
				child, cancel = context.WithCancel(ctx)
				for _, d := range devices {
					if d.Application != nil {
						// Never acknowledge a partially validated native configuration.
						raws, err := prepareNativeDirect(d)
						if err != nil {
							logrus.Warn("native direct configuration rejected")
							continue
						}
						for _, raw := range raws {
							go directWorker(child, d, raw, &targets)
						}
						continue
					}
					for _, m := range d.Template.Commands {
						raw, e := parseDirectCommand(m)
						if e != nil {
							logrus.Warn(e)
							continue
						}
						go directWorker(child, d, raw, &targets)
					}
				}
			} else {
				logrus.Warn(err)
			}
			select {
			case <-ctx.Done():
				if cancel != nil {
					cancel()
				}
				return
			case <-tick.C:
			}
		}
	}()
}

// directTargetGates serializes direct reads to one IP/port in this plugin
// instance, including workers from a canceled projection still closing sockets.
type directTargetGates struct {
	mu     sync.Mutex
	active map[string]*directTargetGate
}
type directTargetGate struct {
	token chan struct{}
	refs  int
}

func (g *directTargetGates) with(ctx context.Context, target string, read func() (map[string]interface{}, error)) (map[string]interface{}, error) {
	g.mu.Lock()
	if g.active == nil {
		g.active = make(map[string]*directTargetGate)
	}
	gate := g.active[target]
	if gate == nil {
		gate = &directTargetGate{token: make(chan struct{}, 1)}
		g.active[target] = gate
	}
	gate.refs++
	g.mu.Unlock()
	defer func() {
		g.mu.Lock()
		defer g.mu.Unlock()
		gate.refs--
		if gate.refs == 0 {
			delete(g.active, target)
		}
	}()
	select {
	case gate.token <- struct{}{}:
		defer func() { <-gate.token }()
	case <-ctx.Done():
		return nil, ctx.Err()
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return read()
}

func validateDirectRead(d httpclient.DirectDevice, raw *tpconfig.CommandRaw) error {
	if raw == nil {
		return fmt.Errorf("missing direct read")
	}
	if raw.FunctionCode != 3 && raw.FunctionCode != 4 {
		return fmt.Errorf("unsupported direct read function")
	}
	if raw.Quantity < 1 || raw.Quantity > 125 || uint32(raw.StartingAddress)+uint32(raw.Quantity) > 65536 || d.UnitID < 1 || d.UnitID > 247 || d.Port < 1 || d.Port > 65535 {
		return fmt.Errorf("invalid direct read bounds")
	}
	return validateDirectLayout(raw)
}

func directTargetAllowed(d httpclient.DirectDevice) bool {
	ip := net.ParseIP(d.Host)
	if ip == nil || !ip.IsPrivate() {
		return false
	}
	for _, target := range strings.Split(os.Getenv("MODBUS_DIRECT_ALLOWED_TARGETS"), ",") {
		if strings.TrimSpace(target) == net.JoinHostPort(d.Host, strconv.Itoa(d.Port)) {
			return true
		}
	}
	return false
}
func prepareNativeDirect(d httpclient.DirectDevice) ([]*tpconfig.CommandRaw, error) {
	if d.Application == nil || !directTargetAllowed(d) || len(d.Template.Commands) < 1 || len(d.Template.Commands) > 64 {
		return nil, fmt.Errorf("native direct scope rejected")
	}
	var raws []*tpconfig.CommandRaw
	identifiers := map[string]bool{}
	for _, m := range d.Template.Commands {
		for k := range m {
			switch k {
			case "FunctionCode", "StartingAddress", "Quantity", "Interval", "Endianess", "DataType", "DataIdentifierListStr", "EquationListStr", "DecimalPlacesListStr":
			default:
				return nil, fmt.Errorf("unknown native direct command field")
			}
		}
		for _, k := range []string{"EquationListStr", "DecimalPlacesListStr"} {
			if v, ok := m[k]; ok {
				if _, ok = v.(string); !ok {
					return nil, fmt.Errorf("invalid native direct transform")
				}
			}
		}
		r, e := parseDirectCommand(m)
		if e != nil {
			return nil, e
		}
		if e = validateDirectRead(d, r); e != nil {
			return nil, e
		}
		if e = validateNativeTransform(r); e != nil {
			return nil, e
		}
		for _, id := range strings.Split(r.DataIdetifierListStr, ",") {
			id = strings.TrimSpace(id)
			if identifiers[id] {
				return nil, fmt.Errorf("duplicate native direct identifier across commands")
			}
			identifiers[id] = true
		}
		raws = append(raws, r)
	}
	return raws, nil
}

func validateNativeTransform(r *tpconfig.CommandRaw) error {
	ids := map[string]bool{}
	for _, i := range strings.Split(r.DataIdetifierListStr, ",") {
		ids[strings.TrimSpace(i)] = true
	}
	if r.EquationListStr != "" {
		equations := strings.Split(r.EquationListStr, ",")
		if len(equations) > len(ids) {
			return fmt.Errorf("native direct equation count mismatch")
		}
		for _, equation := range equations {
			if len(equation) > 1024 {
				return fmt.Errorf("native direct equation too long")
			}
			expression, e := govaluate.NewEvaluableExpression(equation)
			if e != nil {
				return fmt.Errorf("invalid native direct equation")
			}
			for _, v := range expression.Vars() {
				if !ids[v] {
					return fmt.Errorf("unknown native direct equation variable")
				}
			}
		}
	}
	if r.DecimalPlacesListStr != "" {
		places := strings.Split(r.DecimalPlacesListStr, ",")
		if len(places) > len(ids) {
			return fmt.Errorf("native direct decimal count mismatch")
		}
		for _, p := range places {
			n, e := strconv.Atoi(strings.TrimSpace(p))
			if e != nil || n < 0 || n > 15 {
				return fmt.Errorf("invalid native direct decimal places")
			}
		}
	}
	return nil
}

// Read only between two current, installation-bound application receipts.
// No result is returned to the publisher when authorization changes in flight.
func authorizedDirectRead(ctx context.Context, d httpclient.DirectDevice, raw *tpconfig.CommandRaw, confirm func(context.Context, httpclient.DirectDevice) error, read func(context.Context, httpclient.DirectDevice, *tpconfig.CommandRaw) (map[string]interface{}, error)) (map[string]interface{}, error) {
	if d.Application != nil {
		raws, e := prepareNativeDirect(d)
		if e != nil {
			return nil, e
		}
		found := false
		for _, r := range raws {
			if raw != nil && *r == *raw {
				found = true
				break
			}
		}
		if !found {
			return nil, fmt.Errorf("native direct command not in current configuration")
		}
		if e := confirm(ctx, d); e != nil {
			return nil, e
		}
	}
	if e := ctx.Err(); e != nil {
		return nil, e
	}
	values, e := read(ctx, d, raw)
	if e != nil {
		return nil, e
	}
	if d.Application != nil {
		if !directTargetAllowed(d) {
			return nil, fmt.Errorf("native direct scope revoked")
		}
		if e := confirm(ctx, d); e != nil {
			return nil, e
		}
	}
	if e := ctx.Err(); e != nil {
		return nil, e
	}
	return values, nil
}
func directWorker(ctx context.Context, d httpclient.DirectDevice, raw *tpconfig.CommandRaw, targets *directTargetGates) {
	if err := validateDirectRead(d, raw); err != nil || raw.Interval < 1 || raw.Interval > 86400 || !directTargetAllowed(d) {
		return
	}
	ip := net.ParseIP(d.Host)
	tick := time.NewTicker(time.Duration(raw.Interval) * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		default:
		}
		values, err := targets.with(ctx, net.JoinHostPort(ip.String(), strconv.Itoa(d.Port)), func() (map[string]interface{}, error) {
			return authorizedDirectRead(ctx, d, raw, httpclient.ConfirmDirectDevice, readDirect)
		})
		if err == nil {
			select {
			case <-ctx.Done():
				return
			default:
				_ = mqtt.PublishDeviceTelemetry(d.ID, values)
			}
		} else {
			if d.Application != nil {
				logrus.Warn("native direct sample rejected")
			} else {
				logrus.Warnf("direct device %s: %v", d.ID, err)
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
	}
}
func readDirect(ctx context.Context, d httpclient.DirectDevice, raw *tpconfig.CommandRaw) (map[string]interface{}, error) {
	if err := validateDirectRead(d, raw); err != nil {
		return nil, err
	}
	c, err := (&net.Dialer{Timeout: 3 * time.Second}).DialContext(ctx, "tcp", net.JoinHostPort(d.Host, strconv.Itoa(d.Port)))
	if err != nil {
		return nil, err
	}
	defer c.Close()
	stop := context.AfterFunc(ctx, func() { c.Close() })
	defer stop()
	c.SetDeadline(time.Now().Add(3 * time.Second))
	cmd := modbus.NewTCPCommand(d.UnitID, raw.FunctionCode, raw.StartingAddress, raw.Quantity, modbus.EndianessType(raw.Endianess))
	cmd.RequestTransactionID = 1
	req, err := cmd.Serialize()
	if err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if n, err := c.Write(req); err != nil {
		return nil, err
	} else if n != len(req) {
		return nil, io.ErrShortWrite
	}
	h := make([]byte, 6)
	if _, err = io.ReadFull(c, h); err != nil {
		return nil, err
	}
	n := int(binary.BigEndian.Uint16(h[4:6]))
	if (n != 3+int(raw.Quantity)*2 && n != 3) || binary.BigEndian.Uint16(h[2:4]) != 0 || binary.BigEndian.Uint16(h[:2]) != cmd.RequestTransactionID {
		return nil, fmt.Errorf("invalid MBAP")
	}
	body := make([]byte, n)
	if _, err = io.ReadFull(c, body); err != nil {
		return nil, err
	}
	pdu, err := cmd.ParseTCPResponse(append(h, body...))
	if err != nil {
		return nil, err
	}
	if pdu[1] == raw.FunctionCode|0x80 {
		return nil, fmt.Errorf("direct read exception function 0x%02x code 0x%02x", pdu[1], pdu[2])
	}
	values, err := raw.Serialize(pdu)
	if err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	for _, value := range values {
		v, ok := value.(float64)
		if !ok || math.IsNaN(v) || math.IsInf(v, 0) {
			return nil, fmt.Errorf("invalid direct numeric telemetry")
		}
	}
	return values, nil
}

func parseDirectCommand(m map[string]interface{}) (*tpconfig.CommandRaw, error) {
	for key, bounds := range map[string][2]float64{"FunctionCode": {3, 4}, "StartingAddress": {0, 65535}, "Quantity": {1, 125}, "Interval": {1, 86400}} {
		v, ok := m[key].(float64)
		if !ok || math.IsNaN(v) || math.IsInf(v, 0) || math.Trunc(v) != v || v < bounds[0] || v > bounds[1] {
			return nil, fmt.Errorf("invalid direct %s", key)
		}
	}
	if m["StartingAddress"].(float64)+m["Quantity"].(float64) > 65536 {
		return nil, fmt.Errorf("address overflow")
	}
	raw, err := tpconfig.NewCommandRaw(m)
	if err != nil {
		return nil, err
	}
	if err := validateDirectLayout(raw); err != nil {
		return nil, err
	}
	return raw, nil
}

func validateDirectLayout(raw *tpconfig.CommandRaw) error {
	switch raw.Endianess {
	case "BIG", "LITTLE", "BADC", "CDAB":
	default:
		return fmt.Errorf("invalid direct byte order")
	}

	width := map[string]int{"uint16": 1, "int16": 1, "int32": 2, "uint32": 2, "float32": 2, "float64": 4}[raw.DataType]
	if width == 0 || len(strings.Split(raw.DataIdetifierListStr, ","))*width > int(raw.Quantity) {
		return fmt.Errorf("invalid direct type or identifier count")
	}
	seen := map[string]bool{}
	for _, id := range strings.Split(raw.DataIdetifierListStr, ",") {
		id = strings.TrimSpace(id)
		if id == "" || seen[id] {
			return fmt.Errorf("empty or duplicate identifier")
		}
		seen[id] = true
	}
	return nil
}

func directProjectionChange(previous, current string, err error) (bool, string) {
	if err != nil {
		return true, ""
	}
	return previous != current, current
}
