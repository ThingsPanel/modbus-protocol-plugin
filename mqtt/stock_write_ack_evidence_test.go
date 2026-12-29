package mqtt

import (
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"testing"

	globaldata "github.com/ThingsPanel/modbus-protocol-plugin/global_data"
	"github.com/ThingsPanel/tp-protocol-sdk-go/api"
	"github.com/spf13/viper"
)

type syntheticControlMessage struct{ topic string }

func (m syntheticControlMessage) Duplicate() bool   { return false }
func (m syntheticControlMessage) Qos() byte         { return 1 }
func (m syntheticControlMessage) Retained() bool    { return false }
func (m syntheticControlMessage) Topic() string     { return m.topic }
func (m syntheticControlMessage) MessageID() uint16 { return 1 }
func (m syntheticControlMessage) Payload() []byte   { return []byte(`{"generic_register":43}`) }
func (m syntheticControlMessage) Ack()              {}

func fixtureCRC(b []byte) uint16 {
	crc := uint16(65535)
	for _, x := range b {
		crc ^= uint16(x)
		for i := 0; i < 8; i++ {
			if crc&1 == 1 {
				crc = (crc >> 1) ^ 0xa001
			} else {
				crc >>= 1
			}
		}
	}
	return crc
}

func fixtureAck(protocol string, req []byte, kind string) []byte {
	if kind == "exception" {
		if protocol == "MODBUS_RTU" {
			b := []byte{req[0], 0x86, 2, 0, 0}
			binary.LittleEndian.PutUint16(b[3:], fixtureCRC(b[:3]))
			return b
		}
		return []byte{req[0], req[1], 0, 0, 0, 3, req[6], 0x86, 2}
	}
	resp := append([]byte(nil), req...)
	o := 0
	if protocol == "MODBUS_TCP" {
		o = 6
	}
	switch kind {
	case "wrong-unit":
		resp[o]++
	case "wrong-function":
		resp[o+1] = 5
	case "wrong-address":
		resp[o+3]++
	case "wrong-value":
		resp[o+5]++
	case "wrong-transaction":
		resp[1]++
	case "wrong-protocol":
		resp[3]++
	case "empty":
		return nil
	}
	if protocol == "MODBUS_RTU" {
		binary.LittleEndian.PutUint16(resp[6:], fixtureCRC(resp[:6]))
		if kind == "bad-crc" {
			resp[7] ^= 1
		}
	}
	return resp
}

// The synthetic peer never changes its register on malformed ACKs; no hardware, broker, or platform is reachable.
func invokeSyntheticControl(t *testing.T, protocol, kind string) (published bool, simRegister uint16) {
	t.Helper()
	gateway := "synthetic-test-gateway"
	child := "synthetic-test-child"
	cli, srv := net.Pipe()
	defer cli.Close()
	defer srv.Close()
	var conn net.Conn = cli
	globaldata.DeviceConnectionMap.Store(gateway, &conn)
	globaldata.GateWayConfigMap.Store(gateway, &api.DeviceConfigResponseData{ID: gateway, DeviceType: "2", ProtocolType: protocol})
	globaldata.SubDeviceIDAndGateWayIDMap.Store(child, gateway)
	globaldata.SubDeviceConfigMap.Store(child, &api.SubDevice{DeviceID: child, SubDeviceAddr: "1", ProtocolConfigTemplate: map[string]interface{}{"CommandRawList": []interface{}{map[string]interface{}{"FunctionCode": float64(3), "StartingAddress": float64(100), "Quantity": float64(1), "Interval": float64(5), "Endianess": "BIG", "DataType": "uint16", "DataIdentifierListStr": "generic_register", "EquationListStr": "", "DecimalPlacesListStr": ""}}}})
	defer globaldata.DeviceConnectionMap.Delete(gateway)
	defer globaldata.GateWayConfigMap.Delete(gateway)
	defer globaldata.SubDeviceIDAndGateWayIDMap.Delete(child)
	defer globaldata.SubDeviceConfigMap.Delete(child)
	prev := MqttClient
	prevTopic := viper.GetString("mqtt.topic_to_publish_sub")
	rec := &telemetryRecorder{}
	MqttClient = rec
	viper.Set("mqtt.topic_to_publish_sub", "devices/telemetry")
	defer func() { MqttClient = prev; viper.Set("mqtt.topic_to_publish_sub", prevTopic) }()
	done := make(chan struct {
		value uint16
		err   error
	}, 1)
	go func() {
		n := 8
		o := 0
		if protocol == "MODBUS_TCP" {
			n = 12
			o = 6
		}
		req := make([]byte, n)
		_, err := io.ReadFull(srv, req)
		if err == nil && (req[o] != 1 || req[o+1] != 6 || binary.BigEndian.Uint16(req[o+2:]) != 100 || binary.BigEndian.Uint16(req[o+4:]) != 43) {
			err = fmt.Errorf("wrong write request")
		}
		if err == nil && protocol == "MODBUS_RTU" && binary.LittleEndian.Uint16(req[6:]) != fixtureCRC(req[:6]) {
			err = fmt.Errorf("bad outgoing CRC")
		}
		if err == nil && protocol == "MODBUS_TCP" && (binary.BigEndian.Uint16(req[2:]) != 0 || binary.BigEndian.Uint16(req[4:]) != 6) {
			err = fmt.Errorf("bad outgoing MBAP")
		}
		value := uint16(17)
		if err == nil {
			resp := fixtureAck(protocol, req, kind)
			if kind == "valid" {
				value = 43
			}
			if len(resp) > 0 {
				n, writeErr := srv.Write(resp)
				// Strict driver closes after mismatching prefix: partial write
				// of intentionally invalid response is expected.
				if writeErr != nil && (kind == "valid" || n == 0) {
					err = writeErr
				}
			}
			// Empty waits for driver timeout then caller cleanup.
		}
		done <- struct {
			value uint16
			err   error
		}{value, err}
	}()
	messageHandler(nil, syntheticControlMessage{topic: commandPrefix + child})
	got := <-done
	if got.err != nil {
		t.Fatal(got.err)
	}
	if rec.topic != "" {
		if rec.topic != "devices/telemetry" {
			t.Fatalf("unexpected publish topic %q", rec.topic)
		}
		var e struct {
			DeviceID string `json:"device_id"`
			Values   []byte `json:"values"`
		}
		if err := json.Unmarshal([]byte(rec.payload), &e); err != nil {
			t.Fatal(err)
		}
		var values map[string]float64
		if err := json.Unmarshal(e.Values, &values); err != nil {
			t.Fatal(err)
		}
		if e.DeviceID != child || values["generic_register"] != 43 {
			t.Fatal("unexpected publication")
		}
	}
	return rec.topic != "", got.value
}

func TestControlNeverPublishesUnmeasuredRequestedValue(t *testing.T) {
	for _, protocol := range []string{"MODBUS_RTU", "MODBUS_TCP"} {
		kinds := []string{"valid", "wrong-unit", "wrong-function", "wrong-address", "wrong-value", "exception"}
		if protocol == "MODBUS_RTU" {
			kinds = append(kinds, "bad-crc", "empty")
		} else {
			kinds = append(kinds, "wrong-transaction", "wrong-protocol")
		}
		for _, kind := range kinds {
			t.Run(protocol+"/"+kind, func(t *testing.T) {
				published, value := invokeSyntheticControl(t, protocol, kind)
				if published {
					t.Fatal("requested value was published without readback")
				}
				if kind == "valid" {
					if value != 43 {
						t.Fatal("valid fixture did not exercise write")
					}
					return
				}
				if value != 17 {
					t.Fatal("malformed fixture changed simulated register")
				}

			})
		}
	}
}
