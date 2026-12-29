package mqtt

import (
	"bytes"
	"encoding/binary"
	"fmt"
	globaldata "github.com/ThingsPanel/modbus-protocol-plugin/global_data"
	"io"
	"net"
	"testing"
	"time"
)

func testRTU(pdu []byte) []byte {
	return binary.LittleEndian.AppendUint16(append([]byte(nil), pdu...), fixtureCRC(pdu))
}
func testTCP(tx uint16, pdu []byte) []byte {
	header := []byte{0, 0, 0, 0, 0, 0}
	binary.BigEndian.PutUint16(header, tx)
	binary.BigEndian.PutUint16(header[4:], uint16(len(pdu)))
	return append(header, pdu...)
}
func TestWriteACKCorrelation(t *testing.T) {
	for _, proto := range []string{"MODBUS_RTU", "MODBUS_TCP"} {
		frame := testRTU
		if proto == "MODBUS_TCP" {
			frame = func(pdu []byte) []byte { return testTCP(312, pdu) }
		}
		for _, base := range [][]byte{{1, 5, 0, 100, 0xff, 0}, {1, 6, 0, 100, 0, 43}, {1, 15, 0, 100, 0, 9, 2, 0x44, 1}, {1, 16, 0, 100, 0, 2, 4, 0, 43, 0, 44}} {
			ack, err := parseWriteRequest(proto, frame(base))
			if err != nil {
				t.Fatal(err)
			}
			valid := frame(base[:6])
			if err = ack.read(bytes.NewReader(valid)); err != nil {
				t.Fatal(err)
			}
			for _, idx := range []int{0, 1, 3, 5} {
				wrong := append([]byte(nil), base[:6]...)
				wrong[idx] ^= 1
				if err = ack.read(bytes.NewReader(frame(wrong))); err == nil {
					t.Fatalf("%s FC%d accepted mismatched echo index %d", proto, base[1], idx)
				}
			}
			for _, bad := range [][]byte{nil, valid[:len(valid)-1], frame([]byte{1, base[1] | 0x80, 2}), frame([]byte{2, base[1] | 0x80, 2}), frame([]byte{1, base[1] | 0x80, 2, 0})} {
				if err = ack.read(bytes.NewReader(bad)); err == nil {
					t.Fatalf("%s FC%d accepted invalid or exception ACK", proto, base[1])
				}
			}
			if proto == "MODBUS_RTU" {
				corrupt := append([]byte(nil), valid...)
				corrupt[len(corrupt)-1] ^= 1
				if err = ack.read(bytes.NewReader(corrupt)); err == nil {
					t.Fatal("accepted wrong CRC")
				}
			} else {
				for _, idx := range []int{1, 3, 5} {
					wrong := append([]byte(nil), valid...)
					wrong[idx] ^= 1
					if err = ack.read(bytes.NewReader(wrong)); err == nil {
						t.Fatal("accepted malformed MBAP")
					}
				}
			}
		}
		for _, bad := range [][]byte{{0, 6, 0, 100, 0, 43}, {1, 4, 0, 100, 0, 1}, {1, 5, 0, 100, 1, 0}, {1, 16, 0, 100, 0, 2, 2, 0, 43}, {1, 15, 0, 100, 0, 9, 2, 0x44, 0xff}, {1, 16, 0xff, 0xff, 0, 2, 4, 0, 1, 0, 2}} {
			if _, err := parseWriteRequest(proto, frame(bad)); err == nil {
				t.Fatalf("accepted invalid write request %s FC%d", proto, bad[1])
			}
		}
	}
}

// This exercises the actual locked write exchange, not just the decoder.
// The device side is an in-process pipe; a mismatching response must return
// error and close the socket before any future operation.
func TestWriteExchangeReturnsErrorAndClosesOnUnmatchedACK(t *testing.T) {
	for _, proto := range []string{"MODBUS_RTU", "MODBUS_TCP"} {
		frame := testRTU
		if proto == "MODBUS_TCP" {
			frame = func(pdu []byte) []byte { return testTCP(312, pdu) }
		}
		req := frame([]byte{1, 6, 0, 100, 0, 43})
		for _, kind := range []string{"valid", "wrong-value", "exception"} {
			cli, srv := net.Pipe()
			if err := srv.SetReadDeadline(time.Now().Add(time.Second)); err != nil {
				t.Fatal(err)
			}
			var conn net.Conn = cli
			globaldata.DeviceConnectionMap.Store("synthetic-exchange", &conn)
			done := make(chan error, 1)
			go func() {
				got := make([]byte, len(req))
				if _, err := io.ReadFull(srv, got); err != nil {
					done <- err
					return
				}
				if !bytes.Equal(got, req) {
					done <- fmt.Errorf("write request changed")
					return
				}
				_, err := srv.Write(fixtureAck(proto, got, kind))
				done <- err
			}()
			err := handleDeviceConnection("synthetic-exchange", req, "", proto)
			peerErr := <-done
			if peerErr != nil {
				t.Fatal(peerErr)
			}
			if (err == nil) != (kind == "valid") {
				t.Fatalf("%s %s wrong exchange result: %v", proto, kind, err)
			}
			if kind != "valid" {
				if n, err := srv.Read(make([]byte, 1)); n != 0 || err != io.EOF {
					t.Fatalf("bad ACK did not close connection: %v", err)
				}
			}
			cli.Close()
			srv.Close()
			globaldata.DeviceConnectionMap.Delete("synthetic-exchange")
		}
	}
}
