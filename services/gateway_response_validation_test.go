package services

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net"
	"strings"
	"testing"
	"time"

	"github.com/ThingsPanel/modbus-protocol-plugin/modbus"
	"github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
	"github.com/ThingsPanel/tp-protocol-sdk-go/api"
	"github.com/spf13/viper"
)

func gatewayRTUFrame(pdu []byte) []byte {
	result := append([]byte(nil), pdu...)
	// Reference CRC-16/Modbus; construct the in-memory response without
	// sharing the production parser's CRC implementation.
	crc := uint16(0xffff)
	for _, octet := range pdu {
		crc ^= uint16(octet)
		for i := 0; i < 8; i++ {
			if crc&1 != 0 {
				crc = crc>>1 ^ 0xa001
			} else {
				crc >>= 1
			}
		}
	}
	return binary.LittleEndian.AppendUint16(result, crc)
}

func gatewayTCPFrame(tx uint16, pdu []byte) []byte {
	result := make([]byte, 6)
	binary.BigEndian.PutUint16(result, tx)
	binary.BigEndian.PutUint16(result[4:], uint16(len(pdu)))
	return append(result, pdu...)
}

// Exercise the production gateway read handler with an in-memory connection;
// no physical device, MQTT broker or Control API is opened.
func serveGatewayFrame(t *testing.T, request, response []byte, run func(net.Conn) error) error {
	t.Helper()
	client, simulator := net.Pipe()
	defer client.Close()
	defer simulator.Close()
	simulator.SetDeadline(time.Now().Add(3 * time.Second))
	done := make(chan error, 1)
	go func() {
		received := make([]byte, len(request))
		if _, err := io.ReadFull(simulator, received); err != nil {
			done <- err
			return
		}
		if !bytes.Equal(request, received) {
			done <- fmt.Errorf("unexpected wire request")
			return
		}
		_, err := simulator.Write(response)
		done <- err
	}()
	err := run(client)
	client.Close()
	if simErr := <-done; simErr != nil {
		t.Fatalf("simulator: %v", simErr)
	}
	return err
}

func assertGatewayError(t *testing.T, err error, business bool, message string) {
	t.Helper()
	if err == nil {
		t.Fatal("response was unexpectedly accepted")
	}
	var modbusErr *ModbusError
	gotBusiness := errors.As(err, &modbusErr) && modbusErr.Type == ErrorTypeBusiness
	if gotBusiness != business {
		t.Fatalf("business exception = %v, want %v; error: %v", gotBusiness, business, err)
	}
	if business && modbusErr.Code != 2 {
		t.Fatalf("valid exception code changed: %d", modbusErr.Code)
	}
	if message != "" && !strings.Contains(err.Error(), message) {
		t.Fatalf("error %q does not contain %q", err.Error(), message)
	}
}

func TestGatewayRejectsUnverifiedExceptionsBeforeBusinessClassification(t *testing.T) {
	// Keep exception reporting disabled; no broker is needed for parser tests.
	old := viper.GetBool("exception_report.enabled")
	viper.Set("exception_report.enabled", false)
	t.Cleanup(func() { viper.Set("exception_report.enabled", old) })
	subDevice := &api.SubDevice{DeviceID: "synthetic-read-only"}
	gateway := &api.DeviceConfigResponseData{}
	raw := &tpconfig.CommandRaw{FunctionCode: 3, StartingAddress: 100, Quantity: 1, Endianess: "BIG", DataType: "uint16", DataIdetifierListStr: "raw"}
	rtu := modbus.NewRTUCommand(1, 3, 100, 1, modbus.BigEndian)
	rtuReq, err := rtu.Serialize()
	if err != nil {
		t.Fatal(err)
	}
	badCRC := gatewayRTUFrame([]byte{1, 0x83, 2})
	badCRC[len(badCRC)-1] ^= 1
	for _, tc := range []struct {
		name     string
		wire     []byte
		business bool
		message  string
	}{
		{"valid matching exception", gatewayRTUFrame([]byte{1, 0x83, 2}), true, "Modbus exception"},
		{"bad CRC exception", badCRC, false, "CRC mismatch"},
		{"wrong slave exception", gatewayRTUFrame([]byte{2, 0x83, 2}), false, "unit identifier mismatch"},
		{"wrong function exception", gatewayRTUFrame([]byte{1, 0x84, 2}), false, "function code mismatch"},
		{"wrong unit normal", gatewayRTUFrame([]byte{2, 3, 2, 0, 42}), false, "unit identifier mismatch"},
	} {
		t.Run("RTU/"+tc.name, func(t *testing.T) {
			err := serveGatewayFrame(t, rtuReq, tc.wire, func(conn net.Conn) error {
				return sendRTUDataAndProcessResponse(conn, rtuReq, &rtu, raw, subDevice, gateway)
			})
			assertGatewayError(t, err, tc.business, tc.message)
		})
	}

	tcp := modbus.NewTCPCommand(1, 3, 100, 1, modbus.BigEndian)
	tcpReq, err := tcp.Serialize()
	if err != nil {
		t.Fatal(err)
	}
	tx := tcp.RequestTransactionID
	for _, tc := range []struct {
		name     string
		wire     []byte
		business bool
		message  string
	}{
		{"valid matching exception", gatewayTCPFrame(tx, []byte{1, 0x83, 2}), true, "Modbus exception"},
		{"wrong unit exception", gatewayTCPFrame(tx, []byte{2, 0x83, 2}), false, "unit identifier mismatch"},
		{"wrong function exception", gatewayTCPFrame(tx, []byte{1, 0x84, 2}), false, "function code mismatch"},
		{"wrong transaction exception", gatewayTCPFrame(tx+1, []byte{1, 0x83, 2}), false, "TransactionID mismatch"},
		{"wrong normal function", gatewayTCPFrame(tx, []byte{1, 4, 2, 0, 42}), false, "function code mismatch"},
		{"short normal PDU", gatewayTCPFrame(tx, []byte{1, 3, 0}), false, "read response data length mismatch"},
	} {
		t.Run("TCP/"+tc.name, func(t *testing.T) {
			err := serveGatewayFrame(t, tcpReq, tc.wire, func(conn net.Conn) error {
				return sendTCPDataAndProcessResponse(conn, tcpReq, &tcp, raw, "", subDevice, gateway)
			})
			assertGatewayError(t, err, tc.business, tc.message)
		})
	}
}

func TestGatewayRejectsDecodeLayoutOverflowWithoutPublishing(t *testing.T) {
	old := viper.GetBool("exception_report.enabled")
	viper.Set("exception_report.enabled", false)
	t.Cleanup(func() { viper.Set("exception_report.enabled", old) })
	subDevice := &api.SubDevice{DeviceID: "synthetic-read-only"}
	gateway := &api.DeviceConfigResponseData{}
	// The request is for one register, but int32 requires two. Its valid
	// response must still be rejected by the decoder before any telemetry.
	raw := &tpconfig.CommandRaw{FunctionCode: 3, StartingAddress: 100, Quantity: 1, Endianess: "BIG", DataType: "int32", DataIdetifierListStr: "raw"}
	rtu := modbus.NewRTUCommand(1, 3, 100, 1, modbus.BigEndian)
	rtuReq, err := rtu.Serialize()
	if err != nil {
		t.Fatal(err)
	}
	tcp := modbus.NewTCPCommand(1, 3, 100, 1, modbus.BigEndian)
	tcpReq, err := tcp.Serialize()
	if err != nil {
		t.Fatal(err)
	}
	t.Run("RTU", func(t *testing.T) {
		err := serveGatewayFrame(t, rtuReq, gatewayRTUFrame([]byte{1, 3, 2, 0, 42}), func(conn net.Conn) error {
			return sendRTUDataAndProcessResponse(conn, rtuReq, &rtu, raw, subDevice, gateway)
		})
		assertGatewayError(t, err, false, "configured identifiers and int32 width exceed")
	})
	t.Run("TCP", func(t *testing.T) {
		err := serveGatewayFrame(t, tcpReq, gatewayTCPFrame(tcp.RequestTransactionID, []byte{1, 3, 2, 0, 42}), func(conn net.Conn) error {
			return sendTCPDataAndProcessResponse(conn, tcpReq, &tcp, raw, "", subDevice, gateway)
		})
		assertGatewayError(t, err, false, "configured identifiers and int32 width exceed")
	})
}
