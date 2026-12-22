package httpclient

import "fmt"

type DirectDevice struct {
	ID       string `json:"id"`
	Host     string `json:"host"`
	Port     int    `json:"port"`
	UnitID   byte   `json:"unit_id"`
	Template struct {
		Commands []map[string]interface{} `json:"CommandRawList"`
	} `json:"protocol_config_template"`
}

func DirectDevices() ([]DirectDevice, error) {
	if managed == nil {
		return nil, nil
	}
	var r struct {
		Code int `json:"code"`
		Data struct {
			List []DirectDevice `json:"list"`
		} `json:"data"`
	}
	if err := managed.post("/api/v1/plugin/modbus/direct-devices", struct{}{}, &r); err != nil {
		return nil, err
	}
	if r.Code != 200 {
		return nil, fmt.Errorf("direct device list rejected: %d", r.Code)
	}
	return r.Data.List, nil
}
