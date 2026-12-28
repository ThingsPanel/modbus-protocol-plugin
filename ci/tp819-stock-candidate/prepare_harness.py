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
step build-candidate bash "$REPO/ci/tp819-stock-candidate/build_candidate.sh" "$TP819_DRIVER_SOURCE" "$OFFICIAL_CATALOG" "$BASE/private" "$TP819_EVIDENCE" "$TP819_PROJECT"
note "PASS exact candidate source 2560f280092d5331394ffb235a2736a0e50304d2"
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
if ((probe_rc)); then exit "$probe_rc"; fi
note 'PASS GENERIC STOCK MODBUS CANDIDATE: real platform and gateway fixture, local test-only signature; no marketplace, device template, physical, or formal publication claim'
'''
target.write_text(s)
