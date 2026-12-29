"""Transform only a pinned, previously executed stock Linux harness; no template data."""
import hashlib
import pathlib
import sys

source=pathlib.Path(sys.argv[1])
target=pathlib.Path(sys.argv[2])
raw=source.read_bytes()
# Caller archives exact pinned source tree; reject unexpected source bytes too.
assert hashlib.sha256(raw).hexdigest()==sys.argv[3]
s=raw.decode()
def replace_one(old,new):
    global s
    assert s.count(old)==1, old
    s=s.replace(old,new)
replace_one('CI="$REPO/ci/tp819-templates"','CI="$TP819_NATIVE_HARNESS"')
replace_one('TP819 Modbus template platform acceptance: Linux x86_64 GitHub-hosted Docker Engine, no registry/market publication, synthetic fixtures only','TP819 managed Modbus candidate platform acceptance: stock Linux x86_64, ephemeral lab signer, generic synthetic fixtures only; no registry/market')
begin=s.index('# Use exact existing official Modbus image from the signed catalog, no rebuilt driver.')
end=s.index('# Managed Modbus must authenticate its broker client before health starts.')
s=s[:begin]+'''# Managed candidate built from exact accepted source, no registry push.
step build-candidate bash "$REPO/ci/tp819-stock-candidate/build_combined_candidate.sh" "$TP819_DRIVER_SOURCE" "$TP819_EVIDENCE" amd64
step prepare-candidate-lab bash "$REPO/ci/tp819-stock-candidate/prepare_lab_candidate.sh" "$OFFICIAL_CATALOG" "$BASE/private" "$TP819_EVIDENCE" "$TP819_PROJECT"
note "PASS exact combined candidate source f8a5aebddc6df3a679cfa93fd9325d524800a336"
# Same official Agent, isolated test-only catalog root; original platform unchanged.
step start-official-agent python3 tools/agent_host.py up --stack-dir "$PWD" --agent-dir "$PWD/.tp-agent" --agent-bin "$BASE/private/tp-agent-linux-amd64" --catalog "$BASE/private/catalog/plugin-catalog.json" --trust-root "$BASE/private/trust/lab-only-root.pem" --agent-image 'registry.cn-hangzhou.aliyuncs.com/thingspanel/thingspanel-go@sha256:eb1409e8804845420f634a74c314ffc6debd580e52c19d4e6ce8cb8d8e7b0281' --network "${TP819_PROJECT}_thingspanel_network" --defer-scope-watcher
''' + s[end:]
begin=s.index('STAGE=install-official-modbus')
s=s[:begin]+'''STAGE=generic-wire-probe
set +e
PYTHONPATH="$CI" python3 "$REPO/ci/tp819-stock-candidate/probe.py" "$TP819_EVIDENCE/candidate-image.json" > "$BASE/private/generic-probe.log" 2>&1
probe_rc=$?
set -e
# Only fixed synthetic stage names; no payloads, token values, IP or IDs.
grep -E '^(PASS|FAIL_GATE) (install-candidate|RTU|TCP) (exact-image|bind|(bad-crc|wrong-unit|wrong-fc)-(baseline-current|baseline-history|invalid-wire|invalid-no-current-or-history)|recovery-current|recovery-history|cleanup|probe-failed)$' "$BASE/private/generic-probe.log" >> "$E" || true
grep -E '^(PASS|FAIL_GATE) (RTU|TCP)-(valid-coil|valid-u16|valid-i32|matched-ack-no-application|bad-ack-crc|bad-ack-transaction|bad-ack-echo|bad-ack-exception|bad-ack-empty|no-wire-fc02|no-wire-fc04|no-wire-transform|no-wire-fraction|no-wire-overflow) (binding-(template|model-rw|gateway-config|child-config|child-heartbeat|gateway-device|child-device|scope-refresh)|legacy-rw-binding|baseline-current|baseline-history|api-admitted|api-rejected-4xx|no-wire-fresh-polls|no-wire-fresh-measurement|zero-wire-not-point-authorization|write-and-ack-attempt|one-exact-wire-write|independent-measured-current|independent-measured-history|matched-ack-and-independent-poll|ack-only-fresh-polls|ack-only-fresh-measurement|matched-ack-no-applied-no-false-telemetry|invalid-ack-driver-close|invalid-ack-driver-close-no-retry|recovery-polls|recovery-fresh-measurement|invalid-ack-no-false-telemetry|cleanup|legacy-compatibility-case-complete|compatibility-failed)$' "$BASE/private/generic-probe.log" >> "$E" || true
grep -E '^FAIL_BINDING (RTU|TCP)-(valid-coil|valid-u16|valid-i32|matched-ack-no-application|bad-ack-crc|bad-ack-transaction|bad-ack-echo|bad-ack-exception|bad-ack-empty|no-wire-fc02|no-wire-fc04|no-wire-transform|no-wire-fraction|no-wire-overflow) (template|model-rw|gateway-config|child-config|child-heartbeat|gateway-device|child-device|scope-refresh) (HTTP_([1-5][0-9]{2}|UNKNOWN) CODE_(-?[0-9]{1,8}|NONE)|SUBPROCESS_FAILED|ASSERTION_FAILED|ERROR_UNCLASSIFIED)$' "$BASE/private/generic-probe.log" >> "$E" || true
grep -Fx 'PASS synthetic legacy raw compatibility and ACK/measurement separation; NOT CE point authorization, real hardware, or official publication' "$BASE/private/generic-probe.log" >> "$E" || true
if ((probe_rc)); then exit "$probe_rc"; fi
note 'PASS GENERIC STOCK MODBUS CANDIDATE: real platform and gateway fixture, local test-only signature; no marketplace, device template, physical, or formal publication claim'
'''
target.write_text(s)
