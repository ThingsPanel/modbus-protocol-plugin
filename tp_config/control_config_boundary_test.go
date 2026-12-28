package tpconfig

import (
	"math"
	"testing"
)

func safeControlRow() map[string]interface{} {
	return map[string]interface{}{"FunctionCode": float64(3), "StartingAddress": float64(100), "Quantity": float64(1), "Interval": float64(5), "Endianess": "BIG", "DataType": "uint16", "DataIdentifierListStr": "generic_register", "EquationListStr": "", "DecimalPlacesListStr": ""}
}
func TestRejectMalformedControlConfigBeforeNarrowing(t *testing.T) {
	for key, values := range map[string][]float64{
		"FunctionCode":    {0, 5, 259, 3.5, -253, math.NaN(), math.Inf(1)},
		"StartingAddress": {-1, 65536, 65535.5, math.NaN(), math.Inf(-1)},
		"Quantity":        {0, -1, 126, 65537, 1.5, math.NaN(), math.Inf(1)},
		"Interval":        {0, -1, 1.5, math.NaN(), math.Inf(1), 1e30},
	} {
		for _, value := range values {
			row := safeControlRow()
			row[key] = value
			if c, err := NewCommandRaw(row); err == nil {
				t.Fatalf("accepted %s=%v: %+v", key, value, c)
			}
		}
	}
	row := safeControlRow()
	row["StartingAddress"] = float64(65535)
	row["Quantity"] = float64(2)
	if _, err := NewCommandRaw(row); err == nil {
		t.Fatal("accepted wrapping lookup span")
	}
	row["Quantity"] = float64(1)
	c, err := NewCommandRaw(row)
	if err != nil {
		t.Fatal(err)
	}
	if fc, addr, _, err := c.GetWriteCommand("generic_register", float64(2), 0); err != nil || fc != 6 || addr != 65535 {
		t.Fatalf("valid end address: %d %d %v", fc, addr, err)
	}
}
func TestControlSlaveAndMalformedRows(t *testing.T) {
	base := map[string]interface{}{"CommandRawList": []interface{}{safeControlRow()}}
	for _, s := range []string{"0", "-1", "248", "254", "255", "257", "1.2", "NaN", "Inf"} {
		if _, err := NewControlSubDeviceFormConfig(base, s); err == nil {
			t.Fatalf("accepted control station %s", s)
		}
	}
	for _, s := range []string{"1", "247"} {
		if _, err := NewControlSubDeviceFormConfig(base, s); err != nil {
			t.Fatalf("valid control station %s: %v", s, err)
		}
	}
	for _, s := range []string{"254", "255"} {
		if c, err := NewSubDeviceFormConfig(base, s); err != nil || c.SlaveID < 254 {
			t.Fatalf("legacy monitor station %s: %v", s, err)
		}
	}
	for _, v := range []interface{}{float64(257), float64(1.2), math.NaN(), "257", "1.2"} {
		base["SlaveID"] = v
		if _, err := NewControlSubDeviceFormConfig(base, "1"); err == nil {
			t.Fatalf("accepted configured station %v", v)
		}
	}
	delete(base, "SlaveID")
	bad := safeControlRow()
	bad["StartingAddress"] = float64(65536)
	base["CommandRawList"] = []interface{}{safeControlRow(), bad}
	if _, err := NewControlSubDeviceFormConfig(base, "1"); err == nil {
		t.Fatal("malformed row silently hid duplicate mapping")
	}
	if c, err := NewSubDeviceFormConfig(base, "1"); err != nil || len(c.CommandRawList) != 1 {
		t.Fatalf("monitor should preserve valid row: %v", err)
	}
	bad = safeControlRow()
	bad["EquationListStr"] = float64(1)
	base["CommandRawList"] = []interface{}{bad}
	if _, err := NewControlSubDeviceFormConfig(base, "1"); err == nil {
		t.Fatal("malformed equation field silently became raw control")
	}
}
