package services

import (
	"context"
	"encoding/binary"
	httpclient "github.com/ThingsPanel/modbus-protocol-plugin/http_client"
	tpconfig "github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
	"io"
	"net"
	"testing"
)

func TestDirectRealFC03(t *testing.T) {
	ln, e := net.Listen("tcp", "127.0.0.1:0")
	if e != nil {
		t.Fatal(e)
	}
	defer ln.Close()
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
		if req[7] != 3 || binary.BigEndian.Uint16(req[8:10]) != 10 {
			return
		}
		resp := []byte{req[0], req[1], 0, 0, 0, 7, 1, 3, 4, 0, 110, 0, 111}
		c.Write(resp)
	}()
	a := ln.Addr().(*net.TCPAddr)
	raw := &tpconfig.CommandRaw{FunctionCode: 3, StartingAddress: 10, Quantity: 2, Endianess: "BIG", DataType: "uint16", DataIdetifierListStr: "temperature,temperature_2"}
	v, e := readDirect(context.Background(), httpclient.DirectDevice{Host: "127.0.0.1", Port: a.Port, UnitID: 1}, raw)
	if e != nil {
		t.Fatal(e)
	}
	if v["temperature"] != float64(110) || v["temperature_2"] != float64(111) {
		t.Fatal(v)
	}
}

func TestDirectRejectsRawOverflow(t *testing.T) {
	base := map[string]interface{}{"FunctionCode": float64(3), "StartingAddress": float64(0), "Quantity": float64(1), "Interval": float64(5), "Endianess": "BIG", "DataType": "uint16", "DataIdentifierListStr": "temperature"}
	if _, e := parseDirectCommand(base); e != nil {
		t.Fatal(e)
	}
	for key, v := range map[string]float64{"FunctionCode": 259, "StartingAddress": 65536, "Quantity": 65537, "Interval": 0} {
		old := base[key]
		base[key] = v
		if _, e := parseDirectCommand(base); e == nil {
			t.Fatalf("accepted %s overflow", key)
		}
		base[key] = old
	}
	base["Quantity"] = float64(1.5)
	if _, e := parseDirectCommand(base); e == nil {
		t.Fatal("accepted fraction")
	}
}

func TestProjectionRecoversAfterFailure(t *testing.T) {
	_, previous := directProjectionChange("", "null", io.EOF)
	if changed, _ := directProjectionChange(previous, "null", nil); !changed {
		t.Fatal("failed first fetch prevents successful empty snapshot")
	}
	_, previous = directProjectionChange("devices", "devices", io.EOF)
	if changed, _ := directProjectionChange(previous, "devices", nil); !changed {
		t.Fatal("same devices not restarted after failure")
	}
	if changed, _ := directProjectionChange("[]", "[]", nil); changed {
		t.Fatal("stable snapshot restarts workers")
	}
}
func TestDirectRejectsMalformedMBAP(t *testing.T) {
	for _, response := range [][]byte{{0, 1, 0, 1, 0, 5}, {0, 1, 0, 0, 0, 2}, {0, 1, 0, 0, 255, 255}} {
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
			io.ReadFull(c, req)
			c.Write(response)
		}()
		_, e = readDirect(context.Background(), httpclient.DirectDevice{Host: "127.0.0.1", Port: ln.Addr().(*net.TCPAddr).Port, UnitID: 1}, &tpconfig.CommandRaw{FunctionCode: 3, Quantity: 1, Endianess: "BIG", DataType: "uint16", DataIdetifierListStr: "value"})
		ln.Close()
		if e == nil {
			t.Fatal("malformed MBAP accepted")
		}
	}
}
