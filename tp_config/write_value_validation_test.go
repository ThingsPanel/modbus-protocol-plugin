package tpconfig

import (
	"bytes"
	"math"
	"testing"
)

func TestWriteRawValueRangeAddressAndReadbackEligibility(t *testing.T) {
	base := CommandRaw{FunctionCode: 3, StartingAddress: 100, Quantity: 4, Endianess: "BIG", DataType: "uint16", DataIdetifierListStr: "x,y"}
	for _, tc := range []struct {
		typ   string
		value float64
		want  []byte
	}{
		{"int16", -32768, []byte{0x80, 0}}, {"int16", 32767, []byte{0x7f, 0xff}},
		{"uint16", 65535, []byte{0xff, 0xff}}, {"uint16", 0, []byte{0, 0}},
		{"int32", -2147483648, []byte{0x80, 0, 0, 0}}, {"uint32", 4294967295, []byte{0xff, 0xff, 0xff, 0xff}},
		{"float32", 1.5, []byte{0x3f, 0xc0, 0, 0}}, {"float64", 1.5, []byte{0x3f, 0xf8, 0, 0, 0, 0, 0, 0}},
	} {
		c := base
		c.DataType = tc.typ
		if tc.typ == "float64" {
			c.Quantity = 8
		}
		fc, address, b, err := c.GetWriteCommand("x", tc.value, 0)
		if err != nil || address != 100 || !bytes.Equal(b, tc.want) || (len(b) == 2 && fc != 6) || (len(b) > 2 && fc != 16) {
			t.Fatalf("%s unexpected raw encoding %x %v", tc.typ, b, err)
		}
	}
	for _, tc := range []struct {
		typ   string
		value float64
	}{
		{"int16", 32768}, {"int16", -32769}, {"uint16", -1}, {"uint16", 65536}, {"uint16", 0.5},
		{"int32", -2147483649}, {"int32", 2147483648}, {"uint32", 4294967296}, {"uint32", -1},
		{"float32", 1e100}, {"float32", 1e-100}, {"float64", math.Inf(1)}, {"float32", math.NaN()}, {"int64", 1},
	} {
		c := base
		c.DataType = tc.typ
		if tc.typ == "float64" {
			c.Quantity = 8
		}
		if fc, _, b, err := c.GetWriteCommand("x", tc.value, 0); err == nil || fc != 0 || len(b) != 0 {
			t.Fatalf("unsafe value accepted %s %v", tc.typ, tc.value)
		}
	}
	for _, alter := range []func(*CommandRaw){
		func(c *CommandRaw) { c.FunctionCode = 4 },
		func(c *CommandRaw) { c.Endianess = "UNKNOWN" },
		func(c *CommandRaw) { c.EquationListStr = "x*0.1" },
		func(c *CommandRaw) { c.DataIdetifierListStr = "x,x" },
		func(c *CommandRaw) { c.Quantity = 0 },
		func(c *CommandRaw) { c.StartingAddress = 65535; c.DataType = "float32" },
		func(c *CommandRaw) { c.DataType = "int64" },
	} {
		c := base
		alter(&c)
		if fc, _, b, err := c.GetWriteCommand("x", float64(1), 0); err == nil || fc != 0 || len(b) != 0 {
			t.Fatalf("invalid mapping accepted %#v", c)
		}
	}
	c := base
	c.Quantity = 1
	if _, _, _, err := c.GetWriteCommand("y", float64(1), 1); err == nil {
		t.Fatal("accepted beyond declared quantity")
	}
	c = base
	c.StartingAddress = 65535
	if _, _, _, err := c.GetWriteCommand("y", float64(1), 1); err == nil {
		t.Fatal("accepted wraparound")
	}
	if _, _, _, err := base.GetWriteCommand("x", float64(1), -1); err == nil {
		t.Fatal("accepted negative index")
	}
	c = base
	c.FunctionCode = 1
	c.DataType = "coil"
	if fc, addr, b, err := c.GetWriteCommand("y", float64(1), 1); err != nil || fc != 5 || addr != 101 || !bytes.Equal(b, []byte{0xff, 0}) {
		t.Fatal("valid coil mapping rejected")
	}
	c.FunctionCode = 2
	if _, _, _, err := c.GetWriteCommand("y", float64(1), 1); err == nil {
		t.Fatal("accepted input/discrete control")
	}
}

func TestWriteEncodingMatchesIndependentReadDecoder(t *testing.T) {
	for _, order := range []string{"BIG", "LITTLE", "BADC", "CDAB"} {
		for _, tc := range []struct {
			typ      string
			value    float64
			quantity uint16
		}{
			{"int16", -12345, 1}, {"uint16", 54321, 1}, {"int32", -123456789, 2}, {"uint32", 0x12345678, 2},
			{"float32", -123.25, 2}, {"float64", 123.125, 4},
		} {
			c := CommandRaw{FunctionCode: 3, StartingAddress: 100, Quantity: tc.quantity, Endianess: order, DataType: tc.typ, DataIdetifierListStr: "x"}
			_, _, encoded, err := c.GetWriteCommand("x", tc.value, 0)
			if err != nil {
				t.Fatal(err)
			}
			measured, err := c.Serialize(append([]byte{1, 3, byte(len(encoded))}, encoded...))
			if err != nil || measured["x"] != tc.value {
				t.Fatalf("%s %s write/read byte order mismatch: %v %v", order, tc.typ, measured, err)
			}
		}
	}
}
