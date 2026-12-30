package httpclient

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/url"
	"reflect"
	"regexp"
	"strings"
)

type DirectApplication struct {
	Tenant     string `json:"tenantId"`
	Device     string `json:"deviceId"`
	Event      string `json:"eventId"`
	Generation int64  `json:"generation"`
	Digest     string `json:"contentDigest"`
}
type nativeDirectClient struct {
	platform *managedPlatform
	tenants  map[string]bool
}

var nativeDirect *nativeDirectClient
var uuidPattern = regexp.MustCompile("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
var digestPattern = regexp.MustCompile("^[0-9a-f]{64}$")
var errNativeDirect = errors.New("native direct authorization rejected")

func initNativeDirect(address, tenantList, token string) error {
	if address == "" && tenantList == "" {
		nativeDirect = nil
		return nil
	}
	u, e := url.Parse(address)
	if e != nil || u == nil {
		return errNativeDirect
	}
	host := u.Hostname()
	ip := net.ParseIP(host)
	if host != "encore-api" && (ip == nil || !ip.IsPrivate()) {
		return errNativeDirect
	}
	n, err := newNativeDirect(address, tenantList, token)
	if err != nil {
		return err
	}
	nativeDirect = n
	return nil
}
func newNativeDirect(address, tenantList, token string) (*nativeDirectClient, error) {
	p, err := newManagedPlatform(address, token)
	if err != nil {
		return nil, err
	}
	n := &nativeDirectClient{platform: p, tenants: map[string]bool{}}
	for _, raw := range strings.Split(tenantList, ",") {
		t := strings.TrimSpace(raw)
		if !uuidPattern.MatchString(t) || n.tenants[t] {
			return nil, errNativeDirect
		}
		n.tenants[t] = true
	}
	return n, nil
}

// Reject duplicate object keys (including command entries), with bounded nesting.
func uniqueJSON(raw json.RawMessage) error {
	d := json.NewDecoder(bytes.NewReader(raw))
	var value func(int) error
	value = func(depth int) error {
		if depth > 32 {
			return errNativeDirect
		}
		t, e := d.Token()
		if e != nil {
			return e
		}
		switch t {
		case json.Delim('{'):
			seen := map[string]bool{}
			for d.More() {
				key, e := d.Token()
				if e != nil {
					return e
				}
				k, ok := key.(string)
				if !ok || seen[k] {
					return errNativeDirect
				}
				seen[k] = true
				if e = value(depth + 1); e != nil {
					return e
				}
			}
			end, e := d.Token()
			if e != nil || end != json.Delim('}') {
				return errNativeDirect
			}
		case json.Delim('['):
			for d.More() {
				if e = value(depth + 1); e != nil {
					return e
				}
			}
			end, e := d.Token()
			if e != nil || end != json.Delim(']') {
				return errNativeDirect
			}
		}
		return nil
	}
	if e := value(0); e != nil {
		return e
	}
	if _, e := d.Token(); e != io.EOF {
		return errNativeDirect
	}
	return nil
}
func exactFields(raw json.RawMessage, keys ...string) error {
	var m map[string]json.RawMessage
	if json.Unmarshal(raw, &m) != nil || len(m) != len(keys) {
		return errNativeDirect
	}
	for _, k := range keys {
		if _, ok := m[k]; !ok {
			return errNativeDirect
		}
	}
	return nil
}
func (n *nativeDirectClient) validApplication(raw json.RawMessage, expectedID string) (DirectApplication, error) {
	var a DirectApplication
	if uniqueJSON(raw) != nil || exactFields(raw, "tenantId", "deviceId", "eventId", "generation", "contentDigest") != nil || json.Unmarshal(raw, &a) != nil ||
		!n.tenants[a.Tenant] || !uuidPattern.MatchString(a.Device) || a.Device != expectedID || !uuidPattern.MatchString(a.Event) || a.Generation < 1 || !digestPattern.MatchString(a.Digest) {
		return DirectApplication{}, errNativeDirect
	}
	return a, nil
}
func (n *nativeDirectClient) devices(ctx context.Context) ([]DirectDevice, error) {
	var whole json.RawMessage
	if e := n.platform.postContext(ctx, "/api/v1/plugin/modbus/direct-devices", struct{}{}, &whole); e != nil {
		return nil, e
	}
	if uniqueJSON(whole) != nil || exactFields(whole, "code", "data") != nil {
		return nil, errNativeDirect
	}
	var resp struct {
		Code int             `json:"code"`
		Data json.RawMessage `json:"data"`
	}
	if json.Unmarshal(whole, &resp) != nil || resp.Code != 200 || exactFields(resp.Data, "list", "total") != nil {
		return nil, errNativeDirect
	}
	var data struct {
		List  []json.RawMessage `json:"list"`
		Total int               `json:"total"`
	}
	if json.Unmarshal(resp.Data, &data) != nil || data.List == nil || data.Total != len(data.List) || data.Total > 25600 {
		return nil, errNativeDirect
	}
	seen := map[string]bool{}
	var out []DirectDevice
	for _, raw := range data.List {
		if exactFields(raw, "id", "host", "port", "unit_id", "protocol_config_template", "application") != nil {
			return nil, errNativeDirect
		}
		var row DirectDevice
		var fields map[string]json.RawMessage
		if json.Unmarshal(raw, &row) != nil || json.Unmarshal(raw, &fields) != nil || seen[row.ID] ||
			len(row.Template.Commands) < 1 || len(row.Template.Commands) > 64 {
			return nil, errNativeDirect
		}
		if exactFields(fields["protocol_config_template"], "CommandRawList") != nil {
			return nil, errNativeDirect
		}
		a, e := n.validApplication(fields["application"], row.ID)
		if e != nil {
			return nil, e
		}
		row.Application = &a
		seen[row.ID] = true
		out = append(out, row)
	}
	return out, nil
}
func (n *nativeDirectClient) confirm(ctx context.Context, expected DirectDevice) error {
	if expected.Application == nil || ctx.Err() != nil {
		return errNativeDirect
	}
	rows, e := n.devices(ctx)
	if e != nil {
		return e
	}
	found := false
	for _, row := range rows {
		if row.ID == expected.ID {
			found = reflect.DeepEqual(row, expected)
			break
		}
	}
	if !found {
		return errNativeDirect
	}
	var whole json.RawMessage
	req := struct {
		Applications []DirectApplication `json:"applications"`
	}{[]DirectApplication{*expected.Application}}
	if e = n.platform.postContext(ctx, "/api/v1/plugin/device/applied", req, &whole); e != nil {
		return e
	}
	if uniqueJSON(whole) != nil || exactFields(whole, "code", "data") != nil {
		return errNativeDirect
	}
	var response struct {
		Code int             `json:"code"`
		Data json.RawMessage `json:"data"`
	}
	if json.Unmarshal(whole, &response) != nil || response.Code != 200 || exactFields(response.Data, "applications") != nil {
		return errNativeDirect
	}
	var result struct {
		Applications []json.RawMessage `json:"applications"`
	}
	if json.Unmarshal(response.Data, &result) != nil || len(result.Applications) != 1 {
		return errNativeDirect
	}
	echo, e := n.validApplication(result.Applications[0], expected.ID)
	if e != nil || echo != *expected.Application || ctx.Err() != nil {
		return errNativeDirect
	}
	return nil
}

// ConfirmDirectDevice requires a current authorized projection and exact ACK.
// Legacy mode never falls back from a failed native request.
func ConfirmDirectDevice(ctx context.Context, d DirectDevice) error {
	if d.Application == nil {
		if nativeDirect != nil {
			return errNativeDirect
		}
		return ctx.Err()
	}
	if nativeDirect == nil {
		return errNativeDirect
	}
	return nativeDirect.confirm(ctx, d)
}
