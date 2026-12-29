package mqtt

import (
	"fmt"
	"log"
	"net"
	"strings"
	"time"

	globaldata "github.com/ThingsPanel/modbus-protocol-plugin/global_data"
	"github.com/ThingsPanel/modbus-protocol-plugin/modbus"
	tpconfig "github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
	"github.com/ThingsPanel/tp-protocol-sdk-go/api"
	"github.com/sirupsen/logrus"

	tpprotocolsdkgo "github.com/ThingsPanel/tp-protocol-sdk-go"
	MQTT "github.com/eclipse/paho.mqtt.golang"
	"github.com/spf13/viper"
)

type mqttPublisher interface {
	Publish(topic, payload string, qos uint8) error
	SendStatus(deviceID, status string) error
}

var MqttClient mqttPublisher

func InitClient() {
	logrus.Info("创建mqtt客户端")
	// 创建新的MQTT客户端实例
	addr := viper.GetString("mqtt.broker")
	username := viper.GetString("mqtt.username")
	password := viper.GetString("mqtt.password")
	if viper.GetBool("thingspanel.managed") {
		broker, err := connectManagedBroker(addr, username, password)
		if err != nil {
			log.Fatal(err)
		}
		MqttClient = broker
		return
	}
	client := tpprotocolsdkgo.NewMQTTClient(addr, username, password)
	// 尝试连接到MQTT代理
	if err := client.Connect(); err != nil {
		log.Fatalf("连接失败: %v", err)
	}
	logrus.Info("连接成功")
	MqttClient = client
}

func publish(topic, payload string) error {
	qos := viper.GetUint("mqtt.qos")
	// 发布消息
	if err := MqttClient.Publish(topic, string(payload), uint8(qos)); err != nil {
		log.Printf("发布消息失败: %v", err)
		return err
	}
	logrus.Info("发布消息成功:", payload, "主题:", topic)
	return nil
}

// 订阅
func Subscribe() {
	client, ok := MqttClient.(*tpprotocolsdkgo.MQTTClient)
	if !ok {
		return
	}
	// 主题
	topic := viper.GetString("mqtt.topic_to_subscribe")
	qos := viper.GetUint("mqtt.qos")
	// 订阅主题
	if err := client.Subscribe(topic, messageHandler, uint8(qos)); err != nil {
		log.Printf("订阅主题失败: %v", err)
	}
	logrus.Info("订阅主题成功:", topic)

}

// 设备下发消息的回调函数：主题plugin/modbus/# payload：{sub_device_addr:{key:value...},sub_device_addr:{key:value...}}
func messageHandler(client MQTT.Client, msg MQTT.Message) {
	logrus.Info("Received message on topic: ", msg.Topic())
	logrus.Info("Received message: ", string(msg.Payload()))
	// 解析主题获取deviceID（plugin/modbus/devices/telemetry/control/# #为subDeviceID）
	subDeviceID := msg.Topic()[strings.LastIndex(msg.Topic(), "/")+1:]
	var subDevice *api.SubDevice
	if m, exists := globaldata.SubDeviceConfigMap.Load(subDeviceID); !exists {
		logrus.Info("子设备ID缓存中不存在")
		return
	} else {
		subDevice = m.(*api.SubDevice)
	}
	// 获取设备配置
	subDeviceFormConfig, err := tpconfig.NewControlSubDeviceFormConfig(subDevice.ProtocolConfigTemplate, subDevice.SubDeviceAddr)
	if err != nil {
		return
	}
	payloadMap, err := decodeControlPayload(msg, subDevice, subDeviceFormConfig, viper.GetBool("thingspanel.managed"))
	if err != nil {
		logrus.Warn("refusing malformed or mismatched Modbus control payload")
		return
	}
	// 首先遍历dataMap
	for key, value := range payloadMap {
		matches := 0
		for _, raw := range subDeviceFormConfig.CommandRawList {
			for _, configured := range strings.Split(raw.DataIdetifierListStr, ",") {
				if strings.TrimSpace(configured) == key {
					matches++
				}
			}
		}
		if matches != 1 {
			logrus.Warn("refusing ambiguous or unknown Modbus control mapping")
			continue
		}
		// 遍历配置项
		for _, commandRaw := range subDeviceFormConfig.CommandRawList {
			// 遍历配置项的key
			for i, configKey := range strings.Split(commandRaw.DataIdetifierListStr, ",") {
				if key == strings.TrimSpace(configKey) {
					// 根据配置项的数据类型，将value转为对应的数据类型
					if commandRaw.FunctionCode != 0x01 && commandRaw.FunctionCode != 0x03 {
						logrus.Warn("refusing control of read-only or unrecognised Modbus object type")
						continue
					}
					functionCode, startAddress, data, err := commandRaw.GetWriteCommand(key, value, i)
					if err != nil {
						logrus.Info(err)
						continue
					}
					//获取网关配置
					gateWayConfigMap, ok := globaldata.GetGateWayConfigByDeviceID(subDevice.DeviceID)
					if !ok {
						return
					}
					if gateWayConfigMap.ProtocolType == "MODBUS_RTU" {
						// 创建RTUCommand
						// 根据数据长度计算寄存器数量（每个寄存器2字节）
						quantity := uint16(len(data) / 2)
						RTUCommand := modbus.NewRTUCommand(subDeviceFormConfig.SlaveID, functionCode, startAddress, quantity, modbus.EndianessType(commandRaw.Endianess))
						RTUCommand.ValueData = data

						sendData, err := RTUCommand.Serialize()
						if err != nil {
							logrus.Info(err)
							return
						}
						err = handleDeviceConnection(gateWayConfigMap.ID, sendData, gateWayConfigMap.Voucher, "MODBUS_RTU")
						if err != nil {
							logrus.Info(err)
							return
						}
						logrus.Info("Modbus write protocol ACK validated; awaiting measured polling telemetry")

					} else if gateWayConfigMap.ProtocolType == "MODBUS_TCP" {
						// 创建TCPCommand
						// 根据数据长度计算寄存器数量（每个寄存器2字节）
						quantity := uint16(len(data) / 2)
						TCPCommand := modbus.NewTCPCommand(subDeviceFormConfig.SlaveID, functionCode, startAddress, quantity, modbus.EndianessType(commandRaw.Endianess))
						TCPCommand.ValueData = data
						sendData, err := TCPCommand.Serialize()
						if err != nil {
							logrus.Info(err)
							return
						}
						err = handleDeviceConnection(gateWayConfigMap.ID, sendData, gateWayConfigMap.Voucher, "MODBUS_TCP")
						if err != nil {
							logrus.Info(err)
							return
						}
						logrus.Info("Modbus write protocol ACK validated; awaiting measured polling telemetry")
					}
				}
			}
		}

	}
}

// 处理设备连接
func handleDeviceConnection(deviceID string, sendData []byte, _ string, protocolType string) error {
	ack, err := parseWriteRequest(protocolType, sendData)
	if err != nil {
		return err
	}
	lock := globaldata.DeviceLock(deviceID)
	lock.Lock()
	defer lock.Unlock()
	c, exists := globaldata.DeviceConnectionMap.Load(deviceID)
	if !exists {
		return fmt.Errorf("网关没有连接")
	}
	conn := *c.(*net.Conn)
	// Once a write may have reached the wire, a broken exchange has an
	// uncertain outcome. Close rather than reuse a potentially desynchronised
	// connection; never automatically retry the write or publish a value.
	if err = conn.SetWriteDeadline(time.Now().Add(15 * time.Second)); err != nil {
		_ = conn.Close()
		return err
	}
	n, err := conn.Write(sendData)
	if err != nil || n != len(sendData) {
		_ = conn.Close()
		return fmt.Errorf("incomplete Modbus write: %v", err)
	}
	if err = conn.SetReadDeadline(time.Now().Add(15 * time.Second)); err != nil {
		_ = conn.Close()
		return err
	}
	if err = ack.read(conn); err != nil {
		_ = conn.Close()
		return err
	}
	return nil
}
