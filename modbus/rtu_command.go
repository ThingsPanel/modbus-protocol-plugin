package modbus

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"

	"github.com/gofrs/uuid"
)

type RTUCommand struct {
	ID            string // 唯一ID
	MasterCommand        // 嵌入Command结构
	CRC           uint16 // CRC校验值
	Data          []byte
	// 为RTU特定的其他属性，如果有的话
}

func NewRTUCommand(slaveAddress byte, functionCode byte, startingAddress uint16, quantity uint16, endianess EndianessType) RTUCommand {
	// uuid.NewV4().String() 生成唯一ID
	id := uuid.Must(uuid.NewV4()).String()
	return RTUCommand{
		ID: id,
		MasterCommand: MasterCommand{
			SlaveAddress:    slaveAddress,
			FunctionCode:    functionCode,
			StartingAddress: startingAddress,
			Quantity:        quantity,
			Endianess:       endianess,
		},
	}
}

// 序列化RTUCommand,会将CRC校验值附加到序列化后的数据后面并且赋值给RTUCommand.Data
func (r *RTUCommand) Serialize() ([]byte, error) {
	// 使用MasterCommand的序列化方法
	data, err := r.MasterCommand.Serialize()
	if err != nil {
		return nil, err
	}
	// 计算CRC
	crcValue := crc16(data)

	// 创建一个新的buffer来包含序列化后的数据和CRC值
	var buf bytes.Buffer
	buf.Write(data)
	binary.Write(&buf, binary.LittleEndian, crcValue)

	// 将序列化后的结果赋值给r.Data
	r.Data = buf.Bytes()

	return buf.Bytes(), nil
}

// modbus返回的数据校验并去除CRC校验值
func (r *RTUCommand) ParseAndValidateResponse(resp []byte) ([]byte, error) {
	if len(resp) < 5 { // unit + function + at least one data/exception byte + CRC
		return nil, errors.New("response too short")
	}

	// CRC is transmitted little-endian. Never accept an invalid frame.
	receivedCRC := binary.LittleEndian.Uint16(resp[len(resp)-2:])
	pdu := resp[:len(resp)-2]
	computedCRC := crc16(pdu)
	if receivedCRC != computedCRC {
		return nil, fmt.Errorf("CRC mismatch: expected %04X but got %04X", computedCRC, receivedCRC)
	}
	if err := validateResponsePDU(pdu, r.SlaveAddress, r.FunctionCode, r.Quantity); err != nil {
		return nil, err
	}

	// Preserve the existing non-read FC06 length check for normal responses.
	if r.FunctionCode == 0x06 && pdu[1] == r.FunctionCode {
		expectedLen := int(2*r.Quantity) + 5
		if len(resp) != expectedLen {
			return nil, fmt.Errorf("response length mismatch: expected %d but got %d", expectedLen, len(resp))
		}
	}
	return pdu, nil
}
