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
replace_one('TP819 Modbus template platform acceptance: Linux x86_64 GitHub-hosted Docker Engine, no registry/market publication, synthetic fixtures only','TP819 Modbus official default v113 stock Linux x86_64 synthetic fixture; no physical or point-ACL claim')
begin=s.index('# Validate the exact official AMD64 Agent binary')
end=s.index('# Managed Modbus must authenticate its broker client before health starts.')
s=s[:begin]+'''step activate-original-stock python3 "$REPO/ci/tp819-stock-default-v113/official.py" "$TP819_MODE"
grep -E '^PASS (historical-v112|official-default-v113)-signed-preload$' "$BASE/private/activate-original-stock.log" >> "$E"
''' + s[end:]
begin=s.index('STAGE=install-official-modbus')
s=s[:begin]+'''STAGE=generic-wire-probe
set +e
PYTHONPATH="$CI:$REPO/ci/tp819-stock-candidate" python3 "$REPO/ci/tp819-stock-default-v113/final_probe.py" "$TP819_MODE" > "$BASE/private/generic-probe.log" 2>&1
probe_rc=$?
set -e
# Only fixed synthetic stage names; no payloads, token values, IP or IDs.
grep -E '^(PASS|FAIL_GATE) (install-candidate|RTU|TCP) (exact-image|bind|(bad-crc|wrong-unit|wrong-fc)-(baseline-current|baseline-history|invalid-wire|invalid-no-current-or-history)|recovery-current|recovery-history|cleanup|probe-failed)$' "$BASE/private/generic-probe.log" >> "$E" || true
grep -E '^(PASS|FAIL_GATE) (RTU|TCP)-(valid-coil|valid-u16|valid-i32|matched-ack-no-application|bad-ack-crc|bad-ack-transaction|bad-ack-echo|bad-ack-exception|bad-ack-empty|no-wire-fc02|no-wire-fc04|no-wire-transform|no-wire-fraction|no-wire-overflow) (binding-(template|model-rw|gateway-config|child-config|child-heartbeat|gateway-device|child-device|scope-refresh)|legacy-rw-binding|baseline-current|baseline-history|api-admitted|api-rejected-4xx|no-wire-fresh-polls|no-wire-fresh-measurement|zero-wire-not-point-authorization|write-and-ack-attempt|one-exact-wire-write|independent-measured-current|independent-measured-history|matched-ack-and-independent-poll|ack-only-fresh-polls|ack-only-fresh-measurement|matched-ack-no-applied-no-false-telemetry|invalid-ack-driver-close|invalid-ack-driver-close-no-retry|recovery-polls|recovery-fresh-measurement|invalid-ack-no-false-telemetry|cleanup|legacy-compatibility-case-complete|compatibility-failed)$' "$BASE/private/generic-probe.log" >> "$E" || true
grep -E '^FAIL_BINDING (RTU|TCP)-(valid-coil|valid-u16|valid-i32|matched-ack-no-application|bad-ack-crc|bad-ack-transaction|bad-ack-echo|bad-ack-exception|bad-ack-empty|no-wire-fc02|no-wire-fc04|no-wire-transform|no-wire-fraction|no-wire-overflow) (template|model-rw|gateway-config|child-config|child-heartbeat|gateway-device|child-device|scope-refresh) (HTTP_([1-5][0-9]{2}|UNKNOWN) CODE_(-?[0-9]{1,8}|NONE)|SUBPROCESS_FAILED|ASSERTION_FAILED|ERROR_UNCLASSIFIED)$' "$BASE/private/generic-probe.log" >> "$E" || true
grep -Fx 'PASS synthetic legacy raw compatibility and ACK/measurement separation; NOT CE point authorization, real hardware, or official publication' "$BASE/private/generic-probe.log" >> "$E" || true
grep -E '^(PASS|FAIL_GATE) (reapply|RTU|TCP|official-default) (old-version|new-version|official-default-v113-signed-preload|preserved-bindings|preserved-history|new-telemetry|representative-new-rw-binding|fresh-complete|reapply-complete)$' "$BASE/private/generic-probe.log" >> "$E" || true
if ((probe_rc)); then exit "$probe_rc"; fi
grep -Fx "PASS official-default $TP819_MODE-complete" "$BASE/private/generic-probe.log" >/dev/null
note 'PASS original signed default Modbus preload and isolated platform fixture; managed reapply is not automatic UI upgrade; no physical or point-ACL claim'
'''
target.write_text(s)
