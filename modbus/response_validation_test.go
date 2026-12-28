package modbus

import (
	"bytes"
	"encoding/binary"
	"testing"
)

func withRTUCRC(pdu []byte) []byte {
	out := append([]byte(nil), pdu...)
	return binary.LittleEndian.AppendUint16(out, crc16(pdu))
}

func withTCPHeader(tx uint16, pdu []byte) []byte {
	out := make([]byte, 6)
	binary.BigEndian.PutUint16(out, tx)
	binary.BigEndian.PutUint16(out[4:], uint16(len(pdu)))
	return append(out, pdu...)
}

func TestRTURejectsCorruptOrUnrelatedReadResponse(t *testing.T) {
	command := NewRTUCommand(1, 3, 100, 1, BigEndian)
	good := withRTUCRC([]byte{1, 3, 2, 0, 42})
	badCRC := append([]byte(nil), good...)
	badCRC[len(badCRC)-1] ^= 1
	for _, tc := range []struct {
		name string
		wire []byte
	}{
		{"bad CRC", badCRC},
		{"different slave with valid CRC", withRTUCRC([]byte{2, 3, 2, 0, 42})},
		{"different function", withRTUCRC([]byte{1, 4, 2, 0, 42})},
		{"wrong byte count despite matching length", withRTUCRC([]byte{1, 3, 1, 0, 42})},
		{"truncated", good[:len(good)-1]},
		{"wrong exception function", withRTUCRC([]byte{1, 0x84, 2})},
		{"wrong exception slave", withRTUCRC([]byte{2, 0x83, 2})},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got, err := command.ParseAndValidateResponse(tc.wire); err == nil || got != nil {
				t.Fatalf("accepted malformed/unrelated response: %x, error=%v", got, err)
			}
		})
	}
}

func TestTCPRejectsCorruptOrUnrelatedReadResponse(t *testing.T) {
	command := NewTCPCommand(1, 4, 100, 2, BigEndian)
	tx := command.RequestTransactionID
	good := withTCPHeader(tx, []byte{1, 4, 4, 0, 0, 0, 42})
	wrongProtocol := append([]byte(nil), good...)
	wrongProtocol[3] = 1
	for _, tc := range []struct {
		name string
		wire []byte
	}{
		{"different unit", withTCPHeader(tx, []byte{2, 4, 4, 0, 0, 0, 42})},
		{"different function", withTCPHeader(tx, []byte{1, 3, 4, 0, 0, 0, 42})},
		{"different transaction", withTCPHeader(tx+1, []byte{1, 4, 4, 0, 0, 0, 42})},
		{"different protocol", wrongProtocol},
		{"wrong byte count despite matching MBAP length", withTCPHeader(tx, []byte{1, 4, 3, 0, 0, 0, 42})},
		{"wrong quantity despite well-formed short payload", withTCPHeader(tx, []byte{1, 4, 2, 0, 42})},
		{"no function", withTCPHeader(tx, []byte{1})},
		{"missing byte count", withTCPHeader(tx, []byte{1, 4})},
		{"truncated", good[:len(good)-1]},
		{"wrong exception function", withTCPHeader(tx, []byte{1, 0x83, 2})},
		{"wrong exception unit", withTCPHeader(tx, []byte{2, 0x84, 2})},
		{"short exception", withTCPHeader(tx, []byte{1, 0x84})},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got, err := command.ParseTCPResponse(tc.wire); err == nil || got != nil {
				t.Fatalf("accepted malformed/unrelated response: %x, error=%v", got, err)
			}
		})
	}
}

func TestReadResponseValidationPreservesValidReadAndExceptionFrames(t *testing.T) {
	for _, tc := range []struct {
		name string
		fc   byte
		qty  uint16
		pdu  []byte
	}{
		{"FC01", 1, 9, []byte{1, 1, 2, 0x55, 1}},
		{"FC02", 2, 9, []byte{1, 2, 2, 0x55, 1}},
		{"FC03", 3, 1, []byte{1, 3, 2, 0, 42}},
		{"FC04", 4, 2, []byte{1, 4, 4, 0, 0, 0, 42}},
		{"station254", 3, 1, []byte{254, 3, 2, 0, 42}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			rtu := NewRTUCommand(tc.pdu[0], tc.fc, 100, tc.qty, BigEndian)
			tcp := NewTCPCommand(tc.pdu[0], tc.fc, 100, tc.qty, BigEndian)
			for _, pdu := range [][]byte{tc.pdu, {tc.pdu[0], tc.fc | 0x80, 2}} {
				rw := withRTUCRC(pdu)
				tw := withTCPHeader(tcp.RequestTransactionID, pdu)
				if got, err := rtu.ParseAndValidateResponse(rw); err != nil || !bytes.Equal(got, pdu) {
					t.Fatalf("RTU valid response rejected: got %x, err=%v, want %x", got, err, pdu)
				}
				if got, err := tcp.ParseTCPResponse(tw); err != nil || !bytes.Equal(got, pdu) {
					t.Fatalf("TCP valid response rejected: got %x, err=%v, want %x", got, err, pdu)
				}
				if pdu[1]&0x80 != 0 {
					for _, wire := range []struct {
						raw   []byte
						proto string
					}{{rw, "RTU"}, {tw, "TCP"}} {
						isException, code, fc := ParseModbusExceptionResponse(wire.raw, wire.proto)
						if !isException || code != 2 || fc != tc.fc {
							t.Fatalf("exception classification changed")
						}
					}
				}
			}
		})
	}
}
