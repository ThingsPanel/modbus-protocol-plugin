# Existing managed Modbus legacy child payload compatibility

This candidate repairs a source-proven shape mismatch in the existing service-type-1 Modbus legacy telemetry command route; it is not a new command family, permission grant, or platform acceptance.

Stock ThingsPanel backend v1.4.9 (installer 1.4.10, commit 333504939eac3723af937ed5e5171f3ecc3a0dc1):
- pkg/controladmission/expected.go prepares service-type-1 telemetry with LegacyTelemetryID; child device type 3 invokes TransformDurableDownlinkData.
- pkg/controladmission/durable.go wraps one child address in sub_device_data; for the synthetic child bound to station 1 and point generic_probe=1, the exact local transformer outputs:
  `{"sub_device_data":{"1":{"generic_probe":1}}}`.
- internal/adapter/mqttadapter/command.go maps the existing scoped route to plugin/modbus/devices/telemetry/control/<child-id>, retaining the wrapped payload; internal/mosquittodriver/command.go returns authenticated frame.Payload unchanged. The actual prior platform test 52419380293 proved API admission, not the wire payload. Independent local exact-source callback regression reproduces zero write with the nested shape on signed v1.0.2 source bc604b09, read-fix 2560f280 and prior combined tree 52d8934/f8a5aeb; flat synthetic control still reaches valid FC05/06 on those revisions. No protected platform frame or live device was captured.

## Narrow compatibility contract
- Existing flat legacy identifier/value controls keep their original mapped raw value semantics. Malformed JSON, duplicate top-level fields and reserved gateway envelope keys are rejected before a write; no generalized nested routing.
- The newly recognized one-level sub_device_data envelope is admitted only in managed mode and must have exactly one canonical decimal station key and exactly one numeric point. MQTT topic must equal existing commandPrefix plus the actual bound child ID; configured effective slave 1..247 and the current bound child address must exactly agree. No alternate numeric spellings, multiple child stations, multiple points, mixed/extra envelope keys, nested gateways, broadcast or retained/DUP nested messages. Rejected nested batches are not partially applied.
- The decoded point is subject to the same existing unique configured mapping, object type, width, address/quantity, finite value and conversion rules from PR4. Correlated write ACK handling, independent measurement polling, no automatic retry and no requested-value telemetry remain unchanged. It is not permission to operate a manufacturer register; existing managed per-point authorization and revocation gaps remain separate. Flat legacy QoS compatibility is unchanged.
- Before production, actual normal stock synthetic platform binding and native API admission, real broker route, independent fixture wire and readback, invalid envelope/no wire, existing raw positive/negative constraints and packaging must pass. No hardware or published control capability asserted.
