package services

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"io"
	"math"
	"net"
	"os"
	"testing"

	httpclient "github.com/ThingsPanel/modbus-protocol-plugin/http_client"
)

// Verify the existing, published read-only Victron profile across the real
// direct TCP parser and conversion. Only an isolated loopback fixture is used.
func TestVictronDirectProfileWire(t *testing.T) {
	b, err := os.ReadFile("../docs/webthings-gladys-profiles/victron-gx-template/register-profile.json")
	if err != nil {
		t.Fatal(err)
	}
	var p struct {
		UnitID   byte `json:"unit_id"`
		Commands []struct {
			Command    map[string]interface{} `json:"command"`
			FixtureRaw int                    `json:"fixture_raw"`
			Expected   float64                `json:"expected"`
		} `json:"commands"`
	}
	if err = json.Unmarshal(b, &p); err != nil {
		t.Fatal(err)
	}
	if p.UnitID != 100 || len(p.Commands) != 6 {
		t.Fatal("unexpected profile")
	}
	for _, a := range p.Commands {
		a := a
		raw, e := parseDirectCommand(a.Command)
		if e != nil {
			t.Fatal(e)
		}
		t.Run(raw.DataIdetifierListStr, func(t *testing.T) {
			for _, valid := range []bool{true, false} {
				ln, e := net.Listen("tcp", "127.0.0.1:0")
				if e != nil {
					t.Fatal(e)
				}
				go func() {
					c, e := ln.Accept()
					if e != nil {
						return
					}
					defer c.Close()
					req := make([]byte, 12)
					if _, e = io.ReadFull(c, req); e != nil {
						return
					}
					if req[6] != 100 || req[7] != 3 || binary.BigEndian.Uint16(req[8:]) != raw.StartingAddress || binary.BigEndian.Uint16(req[10:]) != 1 {
						return
					}
					if !valid {
						// Legal Modbus exception: missing/unsupported register.
						_, _ = c.Write([]byte{req[0], req[1], 0, 0, 0, 3, 100, 0x83, 2})
						return
					}
					r := []byte{req[0], req[1], 0, 0, 0, 5, 100, 3, 2, 0, 0}
					binary.BigEndian.PutUint16(r[9:], uint16(a.FixtureRaw))
					_, _ = c.Write(r)
				}()
				addr := ln.Addr().(*net.TCPAddr)
				got, e := readDirect(context.Background(), httpclient.DirectDevice{Host: "127.0.0.1", Port: addr.Port, UnitID: p.UnitID}, raw)
				_ = ln.Close()
				if !valid {
					if e == nil || len(got) > 0 {
						t.Fatalf("missing register was reported as valid telemetry: %v", got)
					}
					continue
				}
				if e != nil {
					t.Fatal(e)
				}
				v, ok := got[raw.DataIdetifierListStr].(float64)
				if !ok || math.Abs(v-a.Expected) > 0.00001 {
					t.Fatalf("got %v; want %v", got, a.Expected)
				}
			}
		})
	}
}
