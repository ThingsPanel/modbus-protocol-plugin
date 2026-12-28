package tpconfig

import (
	"reflect"
	"testing"
)

func TestReadDecodeRejectsOutOfBoundsWithoutPartialValues(t *testing.T) {
	for _, tc := range []struct {
		name, kind, identifiers string
		quantity                uint16
		response                []byte
	}{
		{"int32 exceeds one register", "int32", "x", 1, []byte{1, 3, 2, 0, 42}},
		{"uint32 exceeds one register", "uint32", "x", 1, []byte{1, 3, 2, 0, 42}},
		{"float32 exceeds one register", "float32", "x", 1, []byte{1, 3, 2, 0, 42}},
		{"float64 exceeds two registers", "float64", "x", 2, []byte{1, 3, 4, 0, 0, 0, 42}},
		{"second identifier would overrun uint16", "uint16", "x,y", 1, []byte{1, 3, 2, 0, 42}},
		{"second identifier would overrun int32", "int32", "x,y", 2, []byte{1, 3, 4, 0, 0, 0, 42}},
		{"coil identifiers exceed available bits", "coil", "a,b,c,d,e,f,g,h,i", 9, []byte{1, 1, 1, 0xff}},
		{"coil identifiers include padding bits", "coil", "x,y", 1, []byte{1, 1, 1, 0xff}},
		{"coil nine requested but ten identifiers", "coil", "a,b,c,d,e,f,g,h,i,j", 9, []byte{1, 1, 2, 0xff, 0xff}},
		{"declared byte count not equal to payload", "uint16", "x", 1, []byte{1, 3, 1, 0, 42}},
		{"unsupported read type must not fabricate zero", "int64", "x", 4, []byte{1, 3, 8, 0, 0, 0, 0, 0, 0, 0, 42}},
		{"truncated payload", "uint16", "x", 1, []byte{1, 3, 2, 0}},
		{"short PDU", "uint16", "x", 1, []byte{1, 3}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			defer func() {
				if recovered := recover(); recovered != nil {
					t.Fatalf("decoder panicked: %v", recovered)
				}
			}()
			cmd := &CommandRaw{Quantity: tc.quantity, Endianess: "BIG", DataType: tc.kind, DataIdetifierListStr: tc.identifiers}
			got, err := cmd.Serialize(tc.response)
			if err == nil || got != nil {
				t.Fatalf("malformed layout produced values: %v, err=%v", got, err)
			}
		})
	}
}

func TestReadDecodeBoundsPreserveSupportedTypes(t *testing.T) {
	for _, tc := range []struct {
		name, kind, order, ids string
		quantity               uint16
		response               []byte
		want                   map[string]interface{}
	}{
		{"int16", "int16", "BIG", "x", 1, []byte{1, 3, 2, 0xff, 0xff}, map[string]interface{}{"x": float64(-1)}},
		{"uint16 multiple", "uint16", "BIG", "a,b", 2, []byte{1, 3, 4, 0, 42, 0, 43}, map[string]interface{}{"a": float64(42), "b": float64(43)}},
		{"uint16 fewer identifiers than requested", "uint16", "BIG", "x", 2, []byte{1, 3, 4, 0, 42, 0, 43}, map[string]interface{}{"x": float64(42)}},
		{"int32", "int32", "BIG", "x", 2, []byte{1, 3, 4, 0xff, 0xff, 0xff, 0xfe}, map[string]interface{}{"x": float64(-2)}},
		{"uint32 CDAB", "uint32", "CDAB", "x", 2, []byte{1, 4, 4, 0, 42, 0, 0}, map[string]interface{}{"x": float64(42)}},
		{"float32", "float32", "BIG", "x", 2, []byte{1, 3, 4, 0x3f, 0xc0, 0, 0}, map[string]interface{}{"x": float64(1.5)}},
		{"float64", "float64", "BIG", "x", 4, []byte{1, 3, 8, 0x3f, 0xf8, 0, 0, 0, 0, 0, 0}, map[string]interface{}{"x": float64(1.5)}},
		{"coil over byte boundary", "coil", "BIG", "a,b,c,d,e,f,g,h,i", 9, []byte{1, 1, 2, 0x55, 1}, map[string]interface{}{"a": float64(1), "b": float64(0), "c": float64(1), "d": float64(0), "e": float64(1), "f": float64(0), "g": float64(1), "h": float64(0), "i": float64(1)}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			cmd := &CommandRaw{Quantity: tc.quantity, Endianess: tc.order, DataType: tc.kind, DataIdetifierListStr: tc.ids}
			got, err := cmd.Serialize(tc.response)
			if err != nil || !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("read values %v, err=%v, want %v", got, err, tc.want)
			}
		})
	}
}
