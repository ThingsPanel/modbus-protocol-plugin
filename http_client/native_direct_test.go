package httpclient

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

const testTenant = "11111111-1111-4111-8111-111111111111"
const testDevice = "22222222-2222-4222-8222-222222222222"
const testEvent = "33333333-3333-4333-8333-333333333333"

func fixtureApplication() DirectApplication {
	return DirectApplication{testTenant, testDevice, testEvent, 2, strings.Repeat("a", 64)}
}
func fixtureRow() map[string]any {
	return map[string]any{"id": testDevice, "host": "192.168.10.20", "port": 502, "unit_id": 7, "protocol_config_template": map[string]any{"CommandRawList": []map[string]any{{"FunctionCode": 3, "Interval": 10, "StartingAddress": 10, "Quantity": 1, "DataType": "uint16", "DataIdentifierListStr": "fixture_reading", "Endianess": "BIG"}}}, "application": fixtureApplication()}
}
func fixtureList(rows ...map[string]any) any {
	if rows == nil {
		rows = []map[string]any{}
	}
	return map[string]any{"code": 200, "data": map[string]any{"list": rows, "total": len(rows)}}
}
func marshalFixture(t *testing.T, v any) string {
	t.Helper()
	b, e := json.Marshal(v)
	if e != nil {
		t.Fatal(e)
	}
	return string(b)
}
func TestNativeDirectReceipts(t *testing.T) {
	for _, scenario := range []string{"ok", "revoked", "generation changed", "config changed", "wrong echo", "extra echo", "denied", "missing echo", "canceled"} {
		t.Run(scenario, func(t *testing.T) {
			lists, acks := 0, 0
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Header.Get("Authorization") != "Bearer fixture-only" || r.Method != "POST" {
					t.Error("bad authentication")
					w.WriteHeader(401)
					return
				}
				switch r.URL.Path {
				case "/api/v1/plugin/modbus/direct-devices":
					lists++
					row := fixtureRow()
					if lists > 1 {
						switch scenario {
						case "revoked":
							json.NewEncoder(w).Encode(fixtureList())
							return
						case "generation changed":
							a := fixtureApplication()
							a.Generation++
							row["application"] = a
						case "config changed":
							row["port"] = 503
						}
					}
					json.NewEncoder(w).Encode(fixtureList(row))
				case "/api/v1/plugin/device/applied":
					acks++
					var req struct {
						Applications []DirectApplication `json:"applications"`
					}
					if json.NewDecoder(r.Body).Decode(&req) != nil || len(req.Applications) != 1 || req.Applications[0] != fixtureApplication() {
						t.Error("incorrect receipt request")
					}
					echo := fixtureApplication()
					switch scenario {
					case "wrong echo":
						echo.Digest = strings.Repeat("b", 64)
					case "denied":
						w.WriteHeader(409)
						return
					case "extra echo":
						json.NewEncoder(w).Encode(map[string]any{"code": 200, "data": map[string]any{"applications": []DirectApplication{echo, echo}}})
						return
					case "missing echo":
						json.NewEncoder(w).Encode(map[string]any{"code": 200, "data": map[string]any{"applications": []DirectApplication{}}})
						return
					}
					json.NewEncoder(w).Encode(map[string]any{"code": 200, "data": map[string]any{"applications": []DirectApplication{echo}}})
				default:
					t.Error("unexpected route")
					w.WriteHeader(404)
				}
			}))
			defer server.Close()
			n, e := newNativeDirect(server.URL, testTenant, "fixture-only")
			if e != nil {
				t.Fatal(e)
			}
			rows, e := n.devices(context.Background())
			if e != nil || len(rows) != 1 {
				t.Fatalf("list %v %v", rows, e)
			}
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			if scenario == "canceled" {
				cancel()
			}
			e = n.confirm(ctx, rows[0])
			if (e == nil) != (scenario == "ok") {
				t.Fatalf("confirm %v", e)
			}
			if scenario == "revoked" || scenario == "generation changed" || scenario == "config changed" || scenario == "canceled" {
				if acks != 0 {
					t.Fatal("ACK attempted for stale or canceled row")
				}
			} else if acks != 1 {
				t.Fatalf("ACK count %d", acks)
			}
		})
	}
}
func TestNativeDirectMalformedList(t *testing.T) {
	for _, scenario := range []string{"missing", "null", "wrong tenant", "wrong device", "bad digest", "bad generation", "bad event", "duplicate row", "unknown field", "duplicate JSON", "extra template field"} {
		t.Run(scenario, func(t *testing.T) {
			row := fixtureRow()
			a := fixtureApplication()
			switch scenario {
			case "missing":
				delete(row, "application")
			case "null":
				row["application"] = nil
			case "wrong tenant":
				a.Tenant = testDevice
				row["application"] = a
			case "wrong device":
				a.Device = testTenant
				row["application"] = a
			case "bad digest":
				a.Digest = "invalid"
				row["application"] = a
			case "bad generation":
				a.Generation = 0
				row["application"] = a
			case "bad event":
				a.Event = "event"
				row["application"] = a
			case "unknown field":
				row["unknown"] = true
			case "extra template field":
				row["protocol_config_template"] = map[string]any{"CommandRawList": []any{map[string]any{"FunctionCode": 3}}, "unknown": true}
			}
			text := marshalFixture(t, fixtureList(row))
			if scenario == "duplicate row" {
				text = marshalFixture(t, fixtureList(row, row))
			}
			if scenario == "duplicate JSON" {
				text = strings.Replace(text, "\"generation\":2", "\"generation\":1,\"generation\":2", 1)
			}
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path != "/api/v1/plugin/modbus/direct-devices" {
					t.Error("unexpected ACK")
				}
				w.Write([]byte(text))
			}))
			defer server.Close()
			n, e := newNativeDirect(server.URL, testTenant, "fixture-only")
			if e != nil {
				t.Fatal(e)
			}
			if _, e = n.devices(context.Background()); e == nil {
				t.Fatal("malformed list accepted")
			}
		})
	}
}
func TestNativeDirectNeverFallsBack(t *testing.T) {
	prevN, prevM := nativeDirect, managed
	defer func() { nativeDirect, managed = prevN, prevM }()
	legacyCalls := 0
	legacy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		legacyCalls++
		json.NewEncoder(w).Encode(fixtureList(fixtureRow()))
	}))
	defer legacy.Close()
	native := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(503) }))
	defer native.Close()
	managed, _ = newManagedPlatform(legacy.URL, "fixture-only")
	nativeDirect, _ = newNativeDirect(native.URL, testTenant, "fixture-only")
	if _, e := DirectDevices(); e == nil || legacyCalls != 0 {
		t.Fatal("native failure fell back")
	}
	nativeDirect = nil
	if _, e := DirectDevices(); e == nil || legacyCalls != 1 {
		t.Fatal("legacy accepted native application")
	}
}

func TestNativeDirectExplicitPrivateOriginAndLegacyFC03(t *testing.T) {
	prevN, prevM := nativeDirect, managed
	defer func() { nativeDirect, managed = prevN, prevM }()
	for _, address := range []string{"https://example.invalid", "http://127.0.0.1:14000", "http://8.8.8.8:14000", "http://encore-api.evil.invalid:14000"} {
		if e := initNativeDirect(address, testTenant, "fixture-only"); e == nil {
			t.Fatalf("unsafe origin accepted %s", address)
		}
	}
	if e := initNativeDirect("http://encore-api:14000", testTenant, "fixture-only"); e != nil {
		t.Fatal(e)
	}
	if e := initNativeDirect("http://encore-api:14000", "", "fixture-only"); e == nil {
		t.Fatal("missing owner tenant accepted")
	}
	if e := initNativeDirect("", "", "fixture-only"); e != nil {
		t.Fatal(e)
	}
	legacy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		row := fixtureRow()
		delete(row, "application")
		json.NewEncoder(w).Encode(fixtureList(row))
	}))
	defer legacy.Close()
	managed, _ = newManagedPlatform(legacy.URL, "fixture-only")
	rows, e := DirectDevices()
	if e != nil || len(rows) != 1 || rows[0].Application != nil {
		t.Fatalf("legacy FC03 rejected %v %v", rows, e)
	}
}
