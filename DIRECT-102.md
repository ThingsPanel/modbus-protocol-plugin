# 1.0.2 candidate: native Modbus TCP active collection

Based on main fdd13e1 (1.0.1 1d3dfcc plus managed telemetry routing fixes). Gateway mode stays enabled.
Managed GET projection uses POST /api/v1/plugin/modbus/direct-devices with the existing Bearer plugin token; response code200 data.list contains id,host,port,unit_id,protocol_config_template.CommandRawList.
Only explicit private literal IP:port entries in MODBUS_DIRECT_ALLOWED_TARGETS are allowed (empty denies all). Backend projection also applies tenant/installation scope. Each command has its own Interval; connections close after each sample and reconnect next time. Revocation/config change cancels workers within ten seconds; failures fetching authorization cancel workers. Context cancellation closes active sockets.
FC03 only, max125 registers, unit1..247; uint16/int16/int32/uint32/float32/float64, BIG/LITTLE/BADC/CDAB. CommandRaw identifier counts are validated before decoding. Existing original request serialization, TCP parser and CommandRaw conversion are reused. Values publish through original managed MQTT telemetry.
Tests: go test ./... and real FC03 loopback simulator with address10 ->110,111.
Candidate image tp-modbus-official-local:1.0.2; /app/modbus; existing config environment. Health port configured using MODBUS_HTTP_SERVER_ADDRESS, set the desired listen address explicitly.
Simulator fixtures are covered by services/direct_test.go. Deployment operators must supply explicitly authorized private targets.
