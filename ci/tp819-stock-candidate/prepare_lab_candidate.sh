#!/usr/bin/env bash
# Intended ONLY inside the previous isolated hosted stock test. Never official signing or production.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux && "${RUNNER_ARCH:-}" == X64 && "$(id -u)" == 0 ]]
baseline=$(realpath "$1"); private=$(realpath "$2"); evidence=$(realpath "$3"); project="$4"
[[ "$project" =~ ^tp819-ci-[1-9][0-9]*-[1-9][0-9]*$ && "$private" == "$RUNNER_TEMP/$project/private" && "$evidence" == "$RUNNER_TEMP/$project/evidence" ]]
python3 - "$baseline" "$private" "$evidence" "$project" <<'PY'
import hashlib,json,pathlib,sys
baseline,private,evidence=map(pathlib.Path,sys.argv[1:4]);project=sys.argv[4]
old_catalog=json.loads(baseline.read_text())
assert old_catalog['release_tag']=='plugin-connectors-v1.0.2' and old_catalog['target_platform']=='linux/amd64'
old=next(e for e in old_catalog['plugins'] if e['id']=='modbus')
assert old['version']=='1.0.2' and old['source_commit']=='bc604b09f31aaeb49a4fe587094c11886f64614b'
record=json.loads((evidence/'candidate-image.json').read_text())
archive=evidence/'modbus-image-linux-amd64.tar';proof=evidence/'build-source.json'
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
assert record['source_commit']=='105d44d8ff61e77c9dac24293d8685eef4713d48' and record['source_tree']=='4b2e868bb93d9724c71a5b05045fdfecf402e062'
assert record['version']=='1.0.4' and record['image_platform']=='linux/amd64' and record['test_only'] is True and record['tag']==f'thingspanel/modbus-managed:1.0.4-{project}-amd64'
assert record['archive_sha256']==sha(archive) and record['archive_size']==archive.stat().st_size and record['build_source_sha256']==sha(proof)
old.update(version='1.0.4',source_commit=record['source_commit'],installer_commit='a2c8b50b8caea78b704056494ee2a0445151c03b',image_id=record['image_id'],image_archive_sha256=record['archive_sha256'])
(private/'candidate-entry.json').write_text(json.dumps(old))
PY
# Ephemeral per-run only lab key, same previously used stock CI trust boundary. No official key or signing service.
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$private/trust/lab-only-key.pem"
openssl pkey -in "$private/trust/lab-only-key.pem" -pubout -out "$private/trust/lab-only-root.pem"
python3 tools/plugin_catalog.py publish --key "$private/trust/lab-only-key.pem" --out "$private/catalog" --version "$project" --plugin-file "$private/candidate-entry.json"
python3 tools/plugin_catalog.py verify --trust-root "$private/trust/lab-only-root.pem" --catalog "$private/catalog/plugin-catalog.json"
