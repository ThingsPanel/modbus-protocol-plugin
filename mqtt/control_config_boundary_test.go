package mqtt

import (
	globaldata "github.com/ThingsPanel/modbus-protocol-plugin/global_data"
	"github.com/ThingsPanel/tp-protocol-sdk-go/api"
	"net"
	"testing"
	"time"
)

func TestMalformedControlConfigCannotReachWire(t *testing.T) {
	for _, proto := range []string{"MODBUS_RTU", "MODBUS_TCP"} {
		for _, kind := range []string{"function", "address", "quantity", "slave", "ambiguous-row", "equation-type"} {
			t.Run(proto+"/"+kind, func(t *testing.T) {
				gateway, child := "synthetic-config-gateway", "synthetic-config-child"
				cli, srv := net.Pipe()
				defer cli.Close()
				defer srv.Close()
				var conn net.Conn = cli
				globaldata.DeviceConnectionMap.Store(gateway, &conn)
				globaldata.GateWayConfigMap.Store(gateway, &api.DeviceConfigResponseData{ID: gateway, DeviceType: "2", ProtocolType: proto})
				globaldata.SubDeviceIDAndGateWayIDMap.Store(child, gateway)
				defer globaldata.DeviceConnectionMap.Delete(gateway)
				defer globaldata.GateWayConfigMap.Delete(gateway)
				defer globaldata.SubDeviceIDAndGateWayIDMap.Delete(child)
				defer globaldata.SubDeviceConfigMap.Delete(child)
				makeRow := func() map[string]interface{} {
					return map[string]interface{}{"FunctionCode": float64(3), "StartingAddress": float64(100), "Quantity": float64(1), "Interval": float64(5), "Endianess": "BIG", "DataType": "uint16", "DataIdentifierListStr": "generic_register", "EquationListStr": "", "DecimalPlacesListStr": ""}
				}
				row := makeRow()
				rows := []interface{}{row}
				slave := "1"
				switch kind {
				case "function":
					row["FunctionCode"] = float64(259)
				case "address":
					row["StartingAddress"] = float64(65636)
				case "quantity":
					row["Quantity"] = float64(65537)
				case "slave":
					slave = "257"
				case "ambiguous-row":
					bad := makeRow()
					bad["StartingAddress"] = float64(65636)
					rows = append(rows, bad)
				case "equation-type":
					row["EquationListStr"] = float64(1)
				}
				globaldata.SubDeviceConfigMap.Store(child, &api.SubDevice{DeviceID: child, SubDeviceAddr: slave, ProtocolConfigTemplate: map[string]interface{}{"CommandRawList": rows}})
				done := make(chan struct{})
				go func() {
					defer close(done)
					messageHandler(nil, syntheticControlMessage{topic: "plugin/modbus/devices/telemetry/control/" + child})
				}()
				if err := srv.SetReadDeadline(time.Now().Add(300 * time.Millisecond)); err != nil {
					t.Fatal(err)
				}
				buf := make([]byte, 1)
				n, err := srv.Read(buf)
				if n != 0 {
					_ = srv.Close()
					<-done
					t.Fatalf("malformed config reached wire: %x", buf[:n])
				}
				if e, ok := err.(net.Error); !ok || !e.Timeout() {
					t.Fatalf("expected no wire until deadline: %v", err)
				}
				select {
				case <-done:
				default:
					t.Fatal("handler did not reject malformed config promptly")
				}
			})
		}
	}
}
