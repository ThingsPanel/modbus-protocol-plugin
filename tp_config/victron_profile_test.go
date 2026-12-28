package tpconfig

import (
	"encoding/binary"
	"encoding/json"
	"math"
	"os"
	"testing"
)

func TestVictronGXProfile(t *testing.T) {
	b, e := os.ReadFile("../docs/webthings-gladys-profiles/victron-gx-template/register-profile.json")
	if e != nil {
		t.Fatal(e)
	}
	var p struct {
		UnitID   byte `json:"unit_id"`
		Commands []struct {
			Command    map[string]interface{}
			FixtureRaw int `json:"fixture_raw"`
			Expected   float64
		}
	}
	if e = json.Unmarshal(b, &p); e != nil {
		t.Fatal(e)
	}
	if p.UnitID != 100 || len(p.Commands) != 6 {
		t.Fatal("bad profile")
	}
	for _, a := range p.Commands {
		c, e := NewCommandRaw(a.Command)
		if e != nil {
			t.Fatal(e)
		}
		if c.FunctionCode != 3 || c.Quantity != 1 {
			t.Fatal("wrong function or quantity")
		}
		r := []byte{p.UnitID, 3, 2, 0, 0}
		binary.BigEndian.PutUint16(r[3:], uint16(a.FixtureRaw))
		v, e := c.Serialize(r)
		if e != nil {
			t.Fatal(e)
		}
		f, ok := v[c.DataIdetifierListStr].(float64)
		if !ok || math.Abs(f-a.Expected) > 0.0001 {
			t.Fatalf("%s: got %v want %v", c.DataIdetifierListStr, v, a.Expected)
		}
	}
}
