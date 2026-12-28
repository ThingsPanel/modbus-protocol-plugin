package modbus

import "fmt"

// ParseModbusExceptionResponse 解析Modbus异常响应
// 返回 (isException, exceptionCode, functionCode)
func ParseModbusExceptionResponse(data []byte, modbusType string) (bool, byte, byte) {
	if len(data) < 3 {
		return false, 0, 0
	}

	var functionCode byte
	var exceptionCode byte

	if modbusType == "TCP" {
		// TCP格式: [事务ID1, 事务ID2, 协议ID1, 协议ID2, 长度1, 长度2, 单元ID, 功能码|0x80, 异常码]
		if len(data) >= 9 {
			functionCode = data[7]
			if functionCode&0x80 != 0 {
				exceptionCode = data[8]
				return true, exceptionCode, functionCode & 0x7F
			}
		}
	} else {
		// RTU格式: [地址, 功能码|0x80, 异常码, CRC1, CRC2]
		if len(data) >= 3 {
			functionCode = data[1]
			if functionCode&0x80 != 0 {
				exceptionCode = data[2]
				return true, exceptionCode, functionCode & 0x7F
			}
		}
	}

	return false, 0, 0
}

func crc16(data []byte) uint16 {
	const polynomial = 0xA001
	var crc = uint16(0xFFFF)

	for _, byteVal := range data {
		crc ^= uint16(byteVal)
		for i := 0; i < 8; i++ {
			if (crc & 0x0001) != 0 {
				crc = (crc >> 1) ^ polynomial
			} else {
				crc >>= 1
			}
		}
	}
	return crc
}

// validateResponsePDU validates the unit/function identity common to RTU and
// TCP responses. A matched exception has exactly one exception-code byte.
// For read functions, the wire byte count must match the requested quantity
// before the decoder can access the data.
func validateResponsePDU(resp []byte, unit, function byte, quantity uint16) error {
	if len(resp) < 3 {
		return fmt.Errorf("response PDU too short")
	}
	if resp[0] != unit {
		return fmt.Errorf("unit identifier mismatch: expected %d but got %d", unit, resp[0])
	}
	if resp[1] == function|0x80 {
		if len(resp) != 3 {
			return fmt.Errorf("invalid exception response length: %d", len(resp))
		}
		return nil
	}
	if resp[1] != function {
		return fmt.Errorf("function code mismatch: expected 0x%02X but got 0x%02X", function, resp[1])
	}

	var expectedBytes int
	switch function {
	case 0x01, 0x02:
		expectedBytes = (int(quantity) + 7) / 8
	case 0x03, 0x04:
		expectedBytes = int(quantity) * 2
	default:
		// Keep non-read response data handling on its existing path.
		return nil
	}
	if expectedBytes < 1 || expectedBytes > 250 {
		return fmt.Errorf("invalid read quantity: %d", quantity)
	}
	if int(resp[2]) != expectedBytes || len(resp) != 3+expectedBytes {
		return fmt.Errorf("read response data length mismatch: expected %d bytes, byte count %d, actual %d", expectedBytes, resp[2], len(resp)-3)
	}
	return nil
}
