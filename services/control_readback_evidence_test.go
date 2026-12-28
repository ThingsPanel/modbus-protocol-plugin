package services

import (
	"encoding/json"
	"net"
	"testing"

	"github.com/ThingsPanel/modbus-protocol-plugin/modbus"
	"github.com/ThingsPanel/modbus-protocol-plugin/mqtt"
	"github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
	"github.com/ThingsPanel/tp-protocol-sdk-go/api"
	"github.com/spf13/viper"
)

type measuredRecorder struct{ topic, payload string }

func (r *measuredRecorder) Publish(topic, payload string, _ uint8) error {
	r.topic, r.payload = topic, payload
	return nil
}
func (r *measuredRecorder) SendStatus(_, _ string) error { return nil }

// Separate production polling readback evidence: a successful write ACK
// cannot substitute for the independently measured register value.
func TestControlReadbackMeasuredThroughActualPollingHandlers(t *testing.T) {
	previous := mqtt.MqttClient
	old := viper.GetBool("exception_report.enabled")
	defer func() { mqtt.MqttClient = previous; viper.Set("exception_report.enabled", old) }()
	viper.Set("exception_report.enabled", false)
	gateway := &api.DeviceConfigResponseData{ID: "synthetic-readback-gateway", DeviceType: "2"}
	child := &api.SubDevice{DeviceID: "synthetic-readback-child", SubDeviceAddr: "1"}
	raw := &tpconfig.CommandRaw{FunctionCode: 3, StartingAddress: 100, Quantity: 1, Endianess: "BIG", DataType: "uint16", DataIdetifierListStr: "generic_register"}
	for _, protocol := range []string{"RTU", "TCP"} {
		for _, v := range []byte{17, 43} {
			rec := &measuredRecorder{}
			mqtt.MqttClient = rec
			var err error
			pdu := []byte{1, 3, 2, 0, v}
			if protocol == "RTU" {
				req := modbus.NewRTUCommand(1, 3, 100, 1, modbus.BigEndian)
				wire, e := req.Serialize()
				if e != nil {
					t.Fatal(e)
				}
				err = serveGatewayFrame(t, wire, gatewayRTUFrame(pdu), func(c net.Conn) error { return sendRTUDataAndProcessResponse(c, wire, &req, raw, child, gateway) })
			} else {
				req := modbus.NewTCPCommand(1, 3, 100, 1, modbus.BigEndian)
				wire, e := req.Serialize()
				if e != nil {
					t.Fatal(e)
				}
				err = serveGatewayFrame(t, wire, gatewayTCPFrame(req.RequestTransactionID, pdu), func(c net.Conn) error { return sendTCPDataAndProcessResponse(c, wire, &req, raw, "", child, gateway) })
			}
			if err != nil {
				t.Fatal(err)
			}
			if rec.topic != "gateway/telemetry" {
				t.Fatalf("%s expected measured gateway telemetry", protocol)
			}
			var e struct {
				DeviceID string `json:"device_id"`
				Values   []byte `json:"values"`
			}
			if err = json.Unmarshal([]byte(rec.payload), &e); err != nil {
				t.Fatal(err)
			}
			var values struct {
				Sub map[string]map[string]float64 `json:"sub_device_data"`
			}
			if err = json.Unmarshal(e.Values, &values); err != nil {
				t.Fatal(err)
			}
			if e.DeviceID != gateway.ID || values.Sub["1"]["generic_register"] != float64(v) {
				t.Fatalf("%s unmeasured readback", protocol)
			}
		}
	}
}
