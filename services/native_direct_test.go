package services

import (
	"context"
	"errors"
	httpclient "github.com/ThingsPanel/modbus-protocol-plugin/http_client"
	tpconfig "github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
	"testing"
)

func nativeFixture() httpclient.DirectDevice {
	d := httpclient.DirectDevice{ID: "fixture", Host: "192.168.10.20", Port: 502, UnitID: 7, Application: &httpclient.DirectApplication{}}
	d.Template.Commands = []map[string]interface{}{{"FunctionCode": float64(3), "StartingAddress": float64(10), "Quantity": float64(1), "Interval": float64(10), "Endianess": "BIG", "DataType": "uint16", "DataIdentifierListStr": "value"}}
	return d
}
func TestNativeDirectGateBeforeAfterRead(t *testing.T) {
	for _, name := range []string{"success", "fc04", "wrong command", "denied before", "revoked after", "cancel before", "cancel after", "invalid second command", "target denied"} {
		t.Run(name, func(t *testing.T) {
			t.Setenv("MODBUS_DIRECT_ALLOWED_TARGETS", "192.168.10.20:502")
			d := nativeFixture()
			if name == "fc04" {
				d.Template.Commands[0]["FunctionCode"] = float64(4)
			}
			// use explicitly validated raw command, because schema field casing in
			// fixture is shared with the actual provider row parser.
			raw, e := parseDirectCommand(d.Template.Commands[0])
			if e != nil {
				t.Fatal(e)
			}
			if name == "wrong command" {
				raw.StartingAddress++
			}
			if name == "invalid second command" {
				d.Template.Commands = append(d.Template.Commands, map[string]interface{}{"FunctionCode": float64(6)})
			}
			if name == "target denied" {
				t.Setenv("MODBUS_DIRECT_ALLOWED_TARGETS", "")
			}
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			checks, reads := 0, 0
			if name == "cancel before" {
				cancel()
			}
			confirm := func(ctx context.Context, _ httpclient.DirectDevice) error {
				checks++
				if name == "denied before" || name == "revoked after" && checks == 2 {
					return errors.New("denied")
				}
				return ctx.Err()
			}
			read := func(ctx context.Context, _ httpclient.DirectDevice, _ *tpconfig.CommandRaw) (map[string]interface{}, error) {
				reads++
				if name == "cancel after" {
					cancel()
				}
				return map[string]interface{}{"value": float64(42)}, nil
			}
			out, e := authorizedDirectRead(ctx, d, raw, confirm, read)
			if name == "success" || name == "fc04" {
				if e != nil || reads != 1 || checks != 2 || out["value"] != float64(42) {
					t.Fatalf("expected both checks and data: %v %v %d %d", out, e, checks, reads)
				}
				return
			}
			if e == nil || out != nil {
				t.Fatalf("denied sample released %v %v", out, e)
			}
			if (name == "denied before" || name == "cancel before" || name == "invalid second command" || name == "wrong command" || name == "target denied") && reads != 0 {
				t.Fatal("read done before authorization")
			}
		})
	}
}

func TestNativeConfigRejectsMalformedTransforms(t *testing.T) {
	t.Setenv("MODBUS_DIRECT_ALLOWED_TARGETS", "192.168.10.20:502")
	for _, tc := range []struct {
		key   string
		value interface{}
	}{
		{"EquationListStr", 123}, {"EquationListStr", "badVariable*2"}, {"EquationListStr", "value*"}, {"DecimalPlacesListStr", "garbage"}, {"DecimalPlacesListStr", "999"}, {"AnyExtra", true},
	} {
		d := nativeFixture()
		d.Template.Commands[0][tc.key] = tc.value
		if _, err := prepareNativeDirect(d); err == nil {
			t.Fatalf("invalid transform accepted: %s", tc.key)
		}
	}
	d := nativeFixture()
	d.Template.Commands[0]["EquationListStr"] = "value*0.1"
	d.Template.Commands[0]["DecimalPlacesListStr"] = "2"
	if _, e := prepareNativeDirect(d); e != nil {
		t.Fatal(e)
	}
}

func TestExactStandaloneFC03SchemaAndOptionalFields(t *testing.T) {
	t.Setenv("MODBUS_DIRECT_ALLOWED_TARGETS", "192.168.10.20:502")
	// CE v1.4.9 deploy/modbus-native-sync/manifests/standalone.json:
	// seven required fields, optional transforms strings only. Defaults in
	// schema are not permission to invent absent runtime fields.
	for _, key := range []string{"FunctionCode", "Interval", "StartingAddress", "Quantity", "DataType", "DataIdentifierListStr", "Endianess"} {
		d := nativeFixture()
		delete(d.Template.Commands[0], key)
		if _, e := prepareNativeDirect(d); e == nil {
			t.Fatalf("missing required %s accepted", key)
		}
	}
	for _, key := range []string{"EquationListStr", "DecimalPlacesListStr"} {
		d := nativeFixture()
		d.Template.Commands[0][key] = nil
		if _, e := prepareNativeDirect(d); e == nil {
			t.Fatalf("null %s accepted", key)
		}
		d.Template.Commands[0][key] = ""
		if _, e := prepareNativeDirect(d); e != nil {
			t.Fatalf("empty optional %s rejected %v", key, e)
		}
	}
	d := nativeFixture()
	d.Template.Commands = append(d.Template.Commands, d.Template.Commands[0])
	if _, e := prepareNativeDirect(d); e == nil {
		t.Fatal("ambiguous duplicate identifiers across commands accepted")
	}
}
