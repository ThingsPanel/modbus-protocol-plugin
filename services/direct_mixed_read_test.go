package services

import (
	"context"
	"encoding/binary"
	"io"
	"net"
	"testing"
	"time"

	httpclient "github.com/ThingsPanel/modbus-protocol-plugin/http_client"
	tpconfig "github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
)

// Mixed address spaces must never collide. Authorization here is a synthetic
// callback to exercise the existing gate, not a claim of a platform receipt.
// Wire I/O separately uses the explicit loopback-only existing read helper.
func TestMixedDirectSameAddressDistinctFunctionsAndIdentifiers(t *testing.T) {
	t.Setenv("MODBUS_DIRECT_ALLOWED_TARGETS", "192.168.10.20:502")
	d := nativeFixture()
	first := d.Template.Commands[0]
	first["DataIdentifierListStr"] = "holding_value"
	first["EquationListStr"] = ""
	first["DecimalPlacesListStr"] = ""
	second := map[string]interface{}{}
	for k, v := range first {
		second[k] = v
	}
	second["FunctionCode"] = float64(4)
	second["DataIdentifierListStr"] = "input_value"
	d.Template.Commands = append(d.Template.Commands, second)
	raws, err := prepareNativeDirect(d)
	if err != nil || len(raws) != 2 || raws[0].FunctionCode != 3 || raws[1].FunctionCode != 4 || raws[0].StartingAddress != raws[1].StartingAddress {
		t.Fatalf("mixed commands lost: %v", err)
	}
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	wire := httpclient.DirectDevice{Host: "127.0.0.1", Port: ln.Addr().(*net.TCPAddr).Port, UnitID: 7}
	for i, raw := range raws {
		expectedFC := byte(3 + i)
		want := uint16(123 + 333*i)
		result := make(chan error, 1)
		go func() {
			c, e := ln.Accept()
			if e != nil {
				result <- e
				return
			}
			defer c.Close()
			c.SetDeadline(time.Now().Add(2 * time.Second))
			q := make([]byte, 12)
			if _, e = io.ReadFull(c, q); e != nil {
				result <- e
				return
			}
			if binary.BigEndian.Uint16(q[2:4]) != 0 || binary.BigEndian.Uint16(q[4:6]) != 6 || q[6] != 7 || q[7] != expectedFC || binary.BigEndian.Uint16(q[8:10]) != 10 || binary.BigEndian.Uint16(q[10:12]) != 1 {
				result <- io.ErrUnexpectedEOF
				return
			}
			reply := []byte{q[0], q[1], 0, 0, 0, 5, 7, expectedFC, 2, byte(want >> 8), byte(want)}
			_, e = c.Write(reply)
			result <- e
		}()
		checks := 0
		got, e := authorizedDirectRead(context.Background(), d, raw, func(context.Context, httpclient.DirectDevice) error { checks++; return nil }, func(ctx context.Context, _ httpclient.DirectDevice, r *tpconfig.CommandRaw) (map[string]interface{}, error) {
			return readDirect(ctx, wire, r)
		})
		if e != nil || checks != 2 || len(got) != 1 || got[raw.DataIdetifierListStr] != float64(want) {
			t.Fatalf("FC%d wrong output %v, %v, checks %d", expectedFC, got, e, checks)
		}
		if e = <-result; e != nil {
			t.Fatal(e)
		}
	}
	// Duplicate identifier on different register spaces remains ambiguous.
	second["DataIdentifierListStr"] = "holding_value"
	if _, e := prepareNativeDirect(d); e == nil {
		t.Fatal("duplicate identifier accepted across FC03/04")
	}
}
