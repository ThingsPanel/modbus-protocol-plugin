package services

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"fmt"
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
	"time"
)

// StartDirect refreshes the authorized projection; removed devices lose all workers.
func StartDirect(ctx context.Context) {
	go func() {
		var cancel context.CancelFunc
		var previous string
		defer func() {
			if cancel != nil {
				cancel()
			}
		}()
		tick := time.NewTicker(10 * time.Second)
		defer tick.Stop()
		for {
			devices, err := httpclient.DirectDevices()
			encoded, _ := json.Marshal(devices)
			changed, next := directProjectionChange(previous, string(encoded), err)
			if !changed {
				select {
				case <-ctx.Done():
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
					for _, m := range d.Template.Commands {
						raw, e := parseDirectCommand(m)
						if e != nil {
							logrus.Warn(e)
							continue
						}
						go directWorker(child, d, raw)
					}
				}
			} else {
				logrus.Warn(err)
			}
			select {
			case <-ctx.Done():
				return
			case <-tick.C:
			}
		}
	}()
}
func directWorker(ctx context.Context, d httpclient.DirectDevice, raw *tpconfig.CommandRaw) {
	width := map[string]int{"uint16": 1, "int16": 1, "int32": 2, "uint32": 2, "float32": 2, "float64": 4}[raw.DataType]
	if width == 0 || len(strings.Split(raw.DataIdetifierListStr, ","))*width > int(raw.Quantity) {
		return
	}
	if raw.Endianess != "BIG" && raw.Endianess != "LITTLE" && raw.Endianess != "BADC" && raw.Endianess != "CDAB" {
		return
	}
	if raw.Interval < 1 {
		raw.Interval = 1
	}
	if raw.FunctionCode != 3 || raw.Quantity < 1 || raw.Quantity > 125 || uint32(raw.StartingAddress)+uint32(raw.Quantity) > 65536 || d.UnitID < 1 || d.UnitID > 247 || d.Port < 1 || d.Port > 65535 {
		return
	}
	// Only explicit private IP targets from the authenticated projection.
	allowed := false
	for _, target := range strings.Split(os.Getenv("MODBUS_DIRECT_ALLOWED_TARGETS"), ",") {
		if strings.TrimSpace(target) == net.JoinHostPort(d.Host, strconv.Itoa(d.Port)) {
			allowed = true
		}
	}
	if !allowed {
		return
	}
	ip := net.ParseIP(d.Host)
	if ip == nil || !ip.IsPrivate() {
		return
	}
	tick := time.NewTicker(time.Duration(raw.Interval) * time.Second)
	defer tick.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		default:
		}
		values, err := readDirect(ctx, d, raw)
		if err == nil {
			select {
			case <-ctx.Done():
				return
			default:
				_ = mqtt.PublishDeviceTelemetry(d.ID, values)
			}
		} else {
			logrus.Warnf("direct device %s: %v", d.ID, err)
		}
		select {
		case <-ctx.Done():
			return
		case <-tick.C:
		}
	}
}
func readDirect(ctx context.Context, d httpclient.DirectDevice, raw *tpconfig.CommandRaw) (map[string]interface{}, error) {
	c, err := (&net.Dialer{Timeout: 3 * time.Second}).DialContext(ctx, "tcp", net.JoinHostPort(d.Host, strconv.Itoa(d.Port)))
	if err != nil {
		return nil, err
	}
	defer c.Close()
	stop := context.AfterFunc(ctx, func() { c.Close() })
	defer stop()
	c.SetDeadline(time.Now().Add(3 * time.Second))
	cmd := modbus.NewTCPCommand(d.UnitID, 3, raw.StartingAddress, raw.Quantity, modbus.EndianessType(raw.Endianess))
	cmd.RequestTransactionID = 1
	req, err := cmd.Serialize()
	if err != nil {
		return nil, err
	}
	if _, err = c.Write(req); err != nil {
		return nil, err
	}
	h := make([]byte, 6)
	if _, err = io.ReadFull(c, h); err != nil {
		return nil, err
	}
	n := int(binary.BigEndian.Uint16(h[4:6]))
	if n != 3+int(raw.Quantity)*2 || binary.BigEndian.Uint16(h[2:4]) != 0 || binary.BigEndian.Uint16(h[:2]) != 1 {
		return nil, fmt.Errorf("invalid MBAP")
	}
	body := make([]byte, n)
	if _, err = io.ReadFull(c, body); err != nil {
		return nil, err
	}
	if body[0] != d.UnitID || body[1] != 3 || int(body[2]) != int(raw.Quantity)*2 || len(body) != 3+int(raw.Quantity)*2 {
		return nil, fmt.Errorf("invalid FC03 response")
	}
	pdu, err := cmd.ParseTCPResponse(append(h, body...))
	if err != nil {
		return nil, err
	}
	return raw.Serialize(pdu)
}

func parseDirectCommand(m map[string]interface{}) (*tpconfig.CommandRaw, error) {
	for key, bounds := range map[string][2]float64{"FunctionCode": {3, 3}, "StartingAddress": {0, 65535}, "Quantity": {1, 125}, "Interval": {1, 86400}} {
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
	width := map[string]int{"uint16": 1, "int16": 1, "int32": 2, "uint32": 2, "float32": 2, "float64": 4}[raw.DataType]
	if width == 0 || len(strings.Split(raw.DataIdetifierListStr, ","))*width > int(raw.Quantity) {
		return nil, fmt.Errorf("invalid direct type or identifier count")
	}
	seen := map[string]bool{}
	for _, id := range strings.Split(raw.DataIdetifierListStr, ",") {
		id = strings.TrimSpace(id)
		if id == "" || seen[id] {
			return nil, fmt.Errorf("empty or duplicate identifier")
		}
		seen[id] = true
	}
	return raw, nil
}

func directProjectionChange(previous, current string, err error) (bool, string) {
	if err != nil {
		return true, ""
	}
	return previous != current, current
}
