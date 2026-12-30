package httpclient

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
)

type DirectDevice struct {
	Application *DirectApplication `json:"application,omitempty"`
	ID          string             `json:"id"`
	Host        string             `json:"host"`
	Port        int                `json:"port"`
	UnitID      byte               `json:"unit_id"`
	Template    struct {
		Commands []map[string]interface{} `json:"CommandRawList"`
	} `json:"protocol_config_template"`
}

func DirectDevices() ([]DirectDevice, error) {
	return DirectDevicesContext(context.Background())
}

func DirectDevicesContext(ctx context.Context) ([]DirectDevice, error) {
	if nativeDirect != nil {
		return nativeDirect.devices(ctx)
	}
	if managed == nil {
		return nil, nil
	}
	var r struct {
		Code int `json:"code"`
		Data struct {
			List []json.RawMessage `json:"list"`
		} `json:"data"`
	}
	if err := managed.postContext(ctx, "/api/v1/plugin/modbus/direct-devices", struct{}{}, &r); err != nil {
		return nil, err
	}
	if r.Code != 200 {
		return nil, fmt.Errorf("direct device list rejected: %d", r.Code)
	}
	var result []DirectDevice
	for _, raw := range r.Data.List {
		var fields map[string]json.RawMessage
		if err := json.Unmarshal(raw, &fields); err != nil {
			return nil, err
		}
		for k := range fields {
			if strings.EqualFold(k, "application") {
				return nil, fmt.Errorf("native receipt on legacy direct route")
			}
		}
		var d DirectDevice
		if err := json.Unmarshal(raw, &d); err != nil {
			return nil, err
		}
		result = append(result, d)
	}
	return result, nil
}
