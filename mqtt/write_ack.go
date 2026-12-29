package mqtt

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"io"

	globaldata "github.com/ThingsPanel/modbus-protocol-plugin/global_data"
)

// writeACK matches only one response to the exact serialized in-flight write.
// Unsolicited bytes, heartbeat fragments and missing/truncated responses are not
// acknowledgements. No scanning or retrying a write is safe.
type writeACK struct {
	protocol    string
	transaction uint16
	echo        [6]byte // unit + function + address + value (single) or quantity (multiple)
}

func parseWriteRequest(protocol string, req []byte) (writeACK, error) {
	a := writeACK{protocol: protocol}
	var pdu []byte
	switch protocol {
	case "MODBUS_RTU":
		if len(req) < 8 || len(req) > 256 || binary.LittleEndian.Uint16(req[len(req)-2:]) != writeCRC(req[:len(req)-2]) {
			return a, fmt.Errorf("invalid RTU write request CRC or length")
		}
		pdu = req[:len(req)-2]
	case "MODBUS_TCP":
		if len(req) < 12 || len(req) > 260 || binary.BigEndian.Uint16(req[2:4]) != 0 || int(binary.BigEndian.Uint16(req[4:6])) != len(req)-6 {
			return a, fmt.Errorf("invalid TCP write request MBAP")
		}
		a.transaction = binary.BigEndian.Uint16(req[:2])
		pdu = req[6:]
	default:
		return a, fmt.Errorf("unknown Modbus write protocol")
	}
	if len(pdu) < 6 || pdu[0] == 0 || pdu[0] > 247 {
		return a, fmt.Errorf("invalid Modbus write unit or PDU")
	}
	copy(a.echo[:], pdu[:6])
	start := int(binary.BigEndian.Uint16(pdu[2:4]))
	v := int(binary.BigEndian.Uint16(pdu[4:6]))
	switch pdu[1] {
	case 5:
		if len(pdu) != 6 || (v != 0 && v != 0xff00) {
			return a, fmt.Errorf("invalid single-coil write request")
		}
	case 6:
		if len(pdu) != 6 {
			return a, fmt.Errorf("invalid single-register write request")
		}
	case 15, 16:
		max := 1968
		count := (v + 7) / 8
		if pdu[1] == 16 {
			max = 123
			count = v * 2
		}
		if v < 1 || v > max || start+v > 65536 || len(pdu) != 7+count || int(pdu[6]) != count {
			return a, fmt.Errorf("invalid multiple-write request quantity or length")
		}
		if pdu[1] == 15 && v%8 != 0 && pdu[len(pdu)-1]>>uint(v%8) != 0 {
			return a, fmt.Errorf("nonzero unused coil bits")
		}
	default:
		return a, fmt.Errorf("unsupported Modbus write function")
	}
	return a, nil
}

func writeCRC(data []byte) uint16 {
	crc := uint16(0xffff)
	for _, v := range data {
		crc ^= uint16(v)
		for i := 0; i < 8; i++ {
			if crc&1 != 0 {
				crc = crc>>1 ^ 0xa001
			} else {
				crc >>= 1
			}
		}
	}
	return crc
}

func (a writeACK) read(r io.Reader) error {
	var pdu []byte
	switch a.protocol {
	case "MODBUS_RTU":
		prefix := make([]byte, 2)
		if _, err := io.ReadFull(r, prefix); err != nil {
			return fmt.Errorf("read RTU write ACK header: %w", err)
		}
		if prefix[0] != a.echo[0] || (prefix[1] != a.echo[1] && prefix[1] != (a.echo[1]|0x80)) {
			return fmt.Errorf("RTU write ACK unit or function mismatch")
		}
		n := 6
		if prefix[1]&0x80 != 0 {
			n = 3
		}
		rest := make([]byte, n)
		if _, err := io.ReadFull(r, rest); err != nil {
			return fmt.Errorf("read RTU write ACK body: %w", err)
		}
		frame := append(prefix, rest...)
		if binary.LittleEndian.Uint16(frame[len(frame)-2:]) != writeCRC(frame[:len(frame)-2]) {
			return fmt.Errorf("RTU write ACK CRC mismatch")
		}
		pdu = frame[:len(frame)-2]
	case "MODBUS_TCP":
		header := make([]byte, 6)
		if _, err := io.ReadFull(r, header); err != nil {
			return fmt.Errorf("read TCP write ACK MBAP: %w", err)
		}
		if binary.BigEndian.Uint16(header[:2]) != a.transaction || binary.BigEndian.Uint16(header[2:4]) != 0 {
			return fmt.Errorf("TCP write ACK transaction or protocol mismatch")
		}
		n := int(binary.BigEndian.Uint16(header[4:6]))
		if n != 3 && n != 6 {
			return fmt.Errorf("TCP write ACK length mismatch")
		}
		pdu = make([]byte, n)
		if _, err := io.ReadFull(r, pdu); err != nil {
			return fmt.Errorf("read TCP write ACK body: %w", err)
		}
	default:
		return fmt.Errorf("unknown Modbus write protocol")
	}
	if len(pdu) == 3 && pdu[0] == a.echo[0] && pdu[1] == a.echo[1]|0x80 {
		return fmt.Errorf("matched Modbus write exception: 0x%02x: %s", pdu[2], globaldata.GetModbusErrorDesc(pdu[2]))
	}
	if len(pdu) != 6 || !bytes.Equal(pdu, a.echo[:]) {
		return fmt.Errorf("Modbus write ACK exact echo mismatch")
	}
	return nil
}
