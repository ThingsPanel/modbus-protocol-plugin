#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux && "${RUNNER_ARCH:-}" == X64 && "$(id -u)" == 0 ]]
src=$(realpath "$1"); baseline=$(realpath "$2"); private=$(realpath "$3"); evidence=$(realpath "$4"); project="$5"
[[ "$project" =~ ^tp819-ci-[0-9]+-[0-9]+$ && "$private" == "$RUNNER_TEMP/$project/private" && "$evidence" == "$RUNNER_TEMP/$project/evidence" ]]
[[ "$src" == "$RUNNER_TEMP/$project/driver-source" ]]
source_commit=2560f280092d5331394ffb235a2736a0e50304d2
test "$(git -c safe.directory="$src" -C "$src" rev-parse HEAD)" = "$source_commit"
test -z "$(git -c safe.directory="$src" -C "$src" status --porcelain)"
tag="thingspanel/modbus-managed:1.0.3-${project}-amd64"
docker build --platform linux/amd64 --tag "$tag" --file "$src/Dockerfile.managed" "$src"
docker image inspect "$tag" > "$private/candidate-inspect.json"
docker save -o "$evidence/modbus-image-linux-amd64.tar" "$tag"
python3 - "$baseline" "$private" "$evidence" "$tag" "$source_commit" <<'PY'
import hashlib, json, pathlib, sys, tarfile
baseline=pathlib.Path(sys.argv[1]); private=pathlib.Path(sys.argv[2]); evidence=pathlib.Path(sys.argv[3]); tag=sys.argv[4]; commit=sys.argv[5]
image,=json.loads((private/'candidate-inspect.json').read_text())
assert image['Os']=='linux' and image['Architecture']=='amd64'
cfg=image['Config']; assert cfg['User']=='65534:65534' and cfg['Entrypoint']==['/app/tp-plugin-modbus']
assert not any(cfg.get(k) for k in ('Labels','Volumes','OnBuild','Cmd'))
archive=evidence/'modbus-image-linux-amd64.tar'
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def blob(t,d):
    digest=d['digest']; assert digest.startswith('sha256:') and len(digest)==71
    f=t.extractfile('blobs/sha256/'+digest[7:]); assert f is not None
    raw=f.read(); assert len(raw)==d['size'] and hashlib.sha256(raw).hexdigest()==digest[7:]
    return raw
with tarfile.open(archive) as t:
    # Fail if Docker cannot produce compatible indexed archive: don't invent manifest IDs.
    descriptor,=json.load(t.extractfile('index.json'))['manifests']
    manifest=json.loads(blob(t,descriptor)); assert manifest['config']['digest']==image['Id']
    config=json.loads(blob(t,manifest['config']))
    assert config['os']=='linux' and config['architecture']=='amd64'
    for layer in manifest['layers']:blob(t,layer)
    legacy,=json.load(t.extractfile('manifest.json'))
    assert legacy['Config']=='blobs/sha256/'+manifest['config']['digest'][7:]
    assert legacy['Layers']==['blobs/sha256/'+x['digest'][7:] for x in manifest['layers']]
    assert legacy['RepoTags']==[tag]
old=next(e for e in json.loads(baseline.read_text())['plugins'] if e['id']=='modbus')
assert old['version']=='1.0.2' and old['source_commit']=='bc604b09f31aaeb49a4fe587094c11886f64614b'
old.update(version='1.0.3',source_commit=commit,installer_commit='a2c8b50b8caea78b704056494ee2a0445151c03b',image_id=image['Id'], image_archive_sha256=sha(archive))
(private/'candidate-entry.json').write_text(json.dumps(old))
(evidence/'candidate-image.json').write_text(json.dumps({'source_commit':commit,'version':'1.0.3','test_only':True,'image_platform':'linux/amd64','image_id':image['Id'],'manifest_id':descriptor['digest'],'tag':tag,'archive_sha256':sha(archive),'archive_size':archive.stat().st_size},indent=2)+'\n')
PY
# Per-run local test signature, never use official key/credentials; private tree is deleted by original harness.
openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$private/trust/lab-only-key.pem"
openssl pkey -in "$private/trust/lab-only-key.pem" -pubout -out "$private/trust/lab-only-root.pem"
python3 tools/plugin_catalog.py publish --key "$private/trust/lab-only-key.pem" --out "$private/catalog" --version "$project" --plugin-file "$private/candidate-entry.json"
python3 tools/plugin_catalog.py verify --trust-root "$private/trust/lab-only-root.pem" --catalog "$private/catalog/plugin-catalog.json"
