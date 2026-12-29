package mqtt

import (
	"encoding/binary"
	globaldata "github.com/ThingsPanel/modbus-protocol-plugin/global_data"
	tpconfig "github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
	"github.com/ThingsPanel/tp-protocol-sdk-go/api"
	"github.com/spf13/viper"
	"io"
	"net"
	"testing"
	"time"
)

type routeProofMessage struct {
	topic               string
	body                []byte
	duplicate, retained bool
}

func (m routeProofMessage) Duplicate() bool   { return m.duplicate }
func (m routeProofMessage) Qos() byte         { return 1 }
func (m routeProofMessage) Retained() bool    { return m.retained }
func (m routeProofMessage) Topic() string     { return m.topic }
func (m routeProofMessage) MessageID() uint16 { return 1 }
func (m routeProofMessage) Payload() []byte   { return m.body }
func (m routeProofMessage) Ack()              {}

type routeProofRecorder struct{ count int }

func (r *routeProofRecorder) Publish(_, _ string, _ uint8) error { r.count++; return nil }
func (r *routeProofRecorder) SendStatus(_, _ string) error       { return nil }

type routeOptions struct {
	topic               string
	address             string
	configuredSlave     interface{}
	unmanaged           bool
	cacheChildID        string
	duplicate, retained bool
}

func runRouteProof(t *testing.T, protocol string, fc float64, dtype string, payload string, wantWire bool, expectedPublished bool, options routeOptions) {
	t.Helper()
	gateway, child := "fixture-gateway", "fixture-child"
	cli, srv := net.Pipe()
	defer cli.Close()
	defer srv.Close()
	var conn net.Conn = cli
	globaldata.DeviceConnectionMap.Store(gateway, &conn)
	defer globaldata.DeviceConnectionMap.Delete(gateway)
	globaldata.GateWayConfigMap.Store(gateway, &api.DeviceConfigResponseData{ID: gateway, DeviceType: "2", ProtocolType: protocol})
	defer globaldata.GateWayConfigMap.Delete(gateway)
	globaldata.SubDeviceIDAndGateWayIDMap.Store(child, gateway)
	defer globaldata.SubDeviceIDAndGateWayIDMap.Delete(child)
	qty := float64(1)
	if dtype == "int32" {
		qty = 2
	}
	cfg := map[string]interface{}{"CommandRawList": []interface{}{map[string]interface{}{"FunctionCode": fc, "StartingAddress": float64(100), "Quantity": qty, "Interval": float64(5), "Endianess": "BIG", "DataType": dtype, "DataIdentifierListStr": "generic_probe", "EquationListStr": "", "DecimalPlacesListStr": ""}}}
	if options.configuredSlave != nil {
		cfg["SlaveID"] = options.configuredSlave
	}
	addr := options.address
	if addr == "" {
		addr = "1"
	}
	deviceID := options.cacheChildID
	if deviceID == "" {
		deviceID = child
	}
	globaldata.SubDeviceConfigMap.Store(child, &api.SubDevice{DeviceID: deviceID, SubDeviceAddr: addr, ProtocolConfigTemplate: cfg})
	defer globaldata.SubDeviceConfigMap.Delete(child)
	prev := MqttClient
	r := &routeProofRecorder{}
	MqttClient = r
	defer func() { MqttClient = prev }()
	prevManaged := viper.GetBool("thingspanel.managed")
	viper.Set("thingspanel.managed", !options.unmanaged)
	defer viper.Set("thingspanel.managed", prevManaged)
	prevTopic := viper.GetString("mqtt.topic_to_publish_sub")
	viper.Set("mqtt.topic_to_publish_sub", "devices/telemetry")
	defer viper.Set("mqtt.topic_to_publish_sub", prevTopic)
	result := make(chan []byte, 1)
	go func() {
		n := 8
		if protocol == "MODBUS_TCP" {
			n = 12
		}
		if dtype == "int32" {
			n += 5
		}
		req := make([]byte, n)
		_ = srv.SetDeadline(time.Now().Add(400 * time.Millisecond))
		got, e := io.ReadFull(srv, req)
		if e == nil {
			ack := append([]byte(nil), req...)
			if dtype == "int32" {
				if protocol == "MODBUS_TCP" {
					ack = ack[:12]
					binary.BigEndian.PutUint16(ack[4:6], 6)
				} else {
					ack = ack[:8]
					binary.LittleEndian.PutUint16(ack[6:8], fixtureCRC(ack[:6]))
				}
			}
			_, _ = srv.Write(ack)
		} // exact matched echo, synthetic fixture only
		result <- req[:got]
	}()
	topic := options.topic
	if topic == "" {
		topic = commandPrefix + child
	}
	messageHandler(nil, routeProofMessage{topic: topic, body: []byte(payload), duplicate: options.duplicate, retained: options.retained})
	req := <-result
	if !wantWire {
		if len(req) != 0 || r.count != 0 {
			t.Fatalf("unexpected wire or telemetry: bytes=%d published=%d", len(req), r.count)
		}
		t.Log("mismatched or invalid child payload yields zero wire and telemetry")
		return
	}
	o := 0
	if protocol == "MODBUS_TCP" {
		o = 6
	}
	expectedFC := byte(6)
	expectedWord := uint16(1)
	if fc == 1 {
		expectedFC = 5
		expectedWord = 0xff00
	}
	if dtype == "int32" {
		expectedFC = 16
		expectedWord = 2
	}
	n := o + 6 + map[bool]int{true: 2, false: 0}[o == 0]
	if dtype == "int32" {
		n += 5
	}
	if len(req) != n || req[o] != 1 || req[o+1] != expectedFC || binary.BigEndian.Uint16(req[o+2:o+4]) != 100 || binary.BigEndian.Uint16(req[o+4:o+6]) != expectedWord {
		t.Fatalf("unexpected request %x", req)
	}
	if dtype == "int32" && (req[o+6] != 4 || binary.BigEndian.Uint32(req[o+7:o+11]) != 1) {
		t.Fatalf("unexpected multi-register write %x", req)
	}
	gotPublished := r.count > 0
	if gotPublished != expectedPublished {
		t.Fatalf("unexpected telemetry count %d", r.count)
	}
	t.Log("exact fixture write and matched ACK; no synthesized requested-value telemetry")
}

func TestTP819LegacyRouteShape(t *testing.T) {
	for _, proto := range []string{"MODBUS_RTU", "MODBUS_TCP"} {
		for _, c := range []struct {
			fc    float64
			dtype string
		}{{1, "coil"}, {3, "uint16"}, {3, "int32"}} {
			t.Run(proto+"/"+c.dtype+"/nested", func(t *testing.T) {
				runRouteProof(t, proto, c.fc, c.dtype, `{"sub_device_data":{"1":{"generic_probe":1}}}`, true, false, routeOptions{})
			})
			t.Run(proto+"/"+c.dtype+"/flat", func(t *testing.T) {
				runRouteProof(t, proto, c.fc, c.dtype, `{"generic_probe":1}`, true, false, routeOptions{})
			})
		}
	}
}
func TestTP819LegacyNestedRejectsWrongIdentityAndShape(t *testing.T) {
	valid := `{"sub_device_data":{"1":{"generic_probe":1}}}`
	cases := []struct {
		name, payload string
		opts          routeOptions
	}{
		{"wrong-unit", `{"sub_device_data":{"2":{"generic_probe":1}}}`, routeOptions{}},
		{"multi-slave", `{"sub_device_data":{"1":{"generic_probe":1},"2":{"generic_probe":1}}}`, routeOptions{}},
		{"noncanonical-zero", `{"sub_device_data":{"01":{"generic_probe":1}}}`, routeOptions{}},
		{"noninteger", `{"sub_device_data":{"1.0":{"generic_probe":1}}}`, routeOptions{}},
		{"broadcast", `{"sub_device_data":{"0":{"generic_probe":1}}}`, routeOptions{}},
		{"mixed-flat-envelope", `{"generic_probe":1,"sub_device_data":{"1":{"generic_probe":1}}}`, routeOptions{}},
		{"extra-envelope", `{"sub_device_data":{"1":{"generic_probe":1}},"unused":1}`, routeOptions{}},
		{"multi-point", `{"sub_device_data":{"1":{"generic_probe":1,"other":1}}}`, routeOptions{}},
		{"duplicate-outer", `{"sub_device_data":{"1":{"generic_probe":1}},"sub_device_data":{"1":{"generic_probe":1}}}`, routeOptions{}},
		{"duplicate-station", `{"sub_device_data":{"1":{"generic_probe":1},"1":{"generic_probe":1}}}`, routeOptions{}},
		{"duplicate-point", `{"sub_device_data":{"1":{"generic_probe":1,"generic_probe":2}}}`, routeOptions{}},
		{"gateway-envelope", `{"gateway_data":{"generic_probe":1}}`, routeOptions{}},
		{"subgateway-envelope", `{"sub_gateway_data":{"1":{"sub_device_data":{"1":{"generic_probe":1}}}}}`, routeOptions{}},
		{"bad-point-type", `{"sub_device_data":{"1":{"generic_probe":"1"}}}`, routeOptions{}},
		{"unknown-point", `{"sub_device_data":{"1":{"unknown":1}}}`, routeOptions{}},
		{"bad-coil-value", `{"sub_device_data":{"1":{"generic_probe":2}}}`, routeOptions{}},
		{"scope-topic", valid, routeOptions{topic: "other/devices/telemetry/control/fixture-child"}},
		{"different-cache-child", valid, routeOptions{cacheChildID: "different-child"}},
		{"bound-address-mismatch", valid, routeOptions{address: "2", configuredSlave: float64(1)}},
		{"noncanonical-bound-address", `{"sub_device_data":{"01":{"generic_probe":1}}}`, routeOptions{address: "01"}},
		{"unmanaged", valid, routeOptions{unmanaged: true}},
		{"retained", valid, routeOptions{retained: true}},
		{"dup", valid, routeOptions{duplicate: true}},
		{"flat-duplicate", `{"generic_probe":1,"generic_probe":2}`, routeOptions{}},
		{"trailing", valid + "{}", routeOptions{}},
	}
	for _, x := range cases {
		t.Run(x.name, func(t *testing.T) { runRouteProof(t, "MODBUS_RTU", 1, "coil", x.payload, false, false, x.opts) })
	}
}
func TestTP819LegacyFlatCompatibility(t *testing.T) {
	// Existing flat path can hold several point keys and keeps its original
	// QoS flags; nested single-point policy must not accidentally apply to it.
	m := routeProofMessage{topic: commandPrefix + "fixture-child", body: []byte(`{"first":1,"second":2}`), duplicate: true, retained: true}
	values, e := decodeControlPayload(m, &api.SubDevice{DeviceID: "fixture-child", SubDeviceAddr: "1"}, &tpconfig.SubDeviceFormConfig{SlaveID: 1}, false)
	if e != nil || len(values) != 2 || values["first"] != float64(1) || values["second"] != float64(2) {
		t.Fatalf("flat contract changed %v %v", values, e)
	}
}
