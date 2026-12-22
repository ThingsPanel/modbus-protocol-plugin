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
