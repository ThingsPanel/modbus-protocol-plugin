package mqtt

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"strconv"

	tpconfig "github.com/ThingsPanel/modbus-protocol-plugin/tp_config"
	"github.com/ThingsPanel/tp-protocol-sdk-go/api"
	MQTT "github.com/eclipse/paho.mqtt.golang"
)

// uniqueControlObject refuses duplicate members at each envelope level. The
// legacy flat control values remain JSON numbers as before; no coercion.
func uniqueControlObject(raw []byte) (map[string]json.RawMessage, error) {
	d := json.NewDecoder(bytes.NewReader(raw))
	tok, err := d.Token()
	if err != nil || tok != json.Delim('{') {
		return nil, errors.New("control payload must be an object")
	}
	out := map[string]json.RawMessage{}
	for d.More() {
		tok, err = d.Token()
		if err != nil {
			return nil, errors.New("invalid control key")
		}
		key, ok := tok.(string)
		if !ok || key == "" {
			return nil, errors.New("invalid control key")
		}
		if _, ok = out[key]; ok {
			return nil, errors.New("duplicate control key")
		}
		var val json.RawMessage
		if d.Decode(&val) != nil {
			return nil, errors.New("invalid control value")
		}
		out[key] = val
	}
	tok, err = d.Token()
	if err != nil || tok != json.Delim('}') {
		return nil, errors.New("invalid control object")
	}
	var extra json.RawMessage
	if d.Decode(&extra) != io.EOF {
		return nil, errors.New("trailing control payload")
	}
	return out, nil
}

func reservedControlEnvelope(key string) bool {
	return key == "sub_device_data" || key == "gateway_data" || key == "sub_gateway_data"
}

func decodeControlPayload(msg MQTT.Message, target *api.SubDevice, cfg *tpconfig.SubDeviceFormConfig, managed bool) (map[string]interface{}, error) {
	object, err := uniqueControlObject(msg.Payload())
	if err != nil {
		return nil, err
	}
	if nested, ok := object["sub_device_data"]; ok {
		// Stock CE service-type-1 legacy child alias uses this single-level
		// envelope. Never traverse a gateway tree, infer a station, accept
		// broadcast/multi-slave batches, or grant a new writable point.
		if !managed || len(object) != 1 || target == nil || cfg == nil || target.DeviceID == "" ||
			msg.Topic() != commandPrefix+target.DeviceID || msg.Retained() || msg.Duplicate() {
			return nil, errors.New("invalid legacy child control envelope or topic")
		}
		station := strconv.Itoa(int(cfg.SlaveID))
		if cfg.SlaveID < 1 || cfg.SlaveID > 247 || target.SubDeviceAddr != station {
			return nil, errors.New("legacy child station does not match configured slave")
		}
		stations, err := uniqueControlObject(nested)
		if err != nil || len(stations) != 1 {
			return nil, errors.New("legacy child control requires one station")
		}
		raw, ok := stations[station]
		if !ok {
			return nil, errors.New("legacy child station mismatch")
		}
		points, err := uniqueControlObject(raw)
		// Existing flat controls may still contain several identifiers. The
		// nested route deliberately accepts exactly one point so no partial
		// batch mutation semantics or broader authorization are introduced.
		if err != nil || len(points) != 1 {
			return nil, errors.New("legacy child control requires one point")
		}
		values := map[string]interface{}{}
		for key, v := range points {
			if reservedControlEnvelope(key) {
				return nil, errors.New("nested control envelope unsupported")
			}
			var value interface{}
			if json.Unmarshal(v, &value) != nil {
				return nil, errors.New("invalid legacy point value")
			}
			if _, ok := value.(float64); !ok {
				return nil, errors.New("legacy point must be numeric")
			}
			values[key] = value
		}
		// The same original exact mapping/quantity/value restrictions and
		// correlated ACK handling in messageHandler apply to this point.
		return values, nil
	}
	for key := range object {
		if reservedControlEnvelope(key) {
			return nil, errors.New("unsupported control envelope")
		}
	}
	// Preserve legacy flat mapping/value semantics, with duplicate key and
	// malformed top-level objects rejected before any write.
	values := map[string]interface{}{}
	for key, raw := range object {
		var value interface{}
		if json.Unmarshal(raw, &value) != nil {
			return nil, errors.New("invalid control field")
		}
		values[key] = value
	}
	return values, nil
}
