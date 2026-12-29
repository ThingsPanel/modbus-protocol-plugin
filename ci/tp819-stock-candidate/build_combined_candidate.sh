#!/usr/bin/env bash
# Local review only. Intended solely for native hosted Linux candidate CI, never laptop/production.
set -Eeuo pipefail
umask 077
src=$(realpath "$1"); out=$(realpath "$2"); arch=$3
SOURCE=105d44d8ff61e77c9dac24293d8685eef4713d48
TREE=4b2e868bb93d9724c71a5b05045fdfecf402e062
DOCKERFILE_SHA=ab08077a95796535cb06e390a13359fc1659aec232b9bd5024f42305120c0edc
VERSION=1.0.4
here=$(dirname "$(realpath "$0")")
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux && "${GITHUB_REPOSITORY:-}" == ThingsPanel/modbus-protocol-plugin ]]
[[ "${TP819_PROJECT:-}" =~ ^tp819-ci-[1-9][0-9]*-[1-9][0-9]*$ ]]
[[ "$src" == "$RUNNER_TEMP/$TP819_PROJECT/driver-source" && "$out" == "$RUNNER_TEMP/$TP819_PROJECT/evidence" ]]
case "$arch" in
  amd64) [[ "$RUNNER_ARCH" == X64 && "$(uname -m)" == x86_64 && "$(docker info --format '{{.Architecture}}')" =~ ^(x86_64|amd64)$ ]];;
  arm64) [[ "$RUNNER_ARCH" == ARM64 && "$(uname -m)" == aarch64 && "$(docker info --format '{{.Architecture}}')" =~ ^(aarch64|arm64)$ ]];;
  *) exit 2;;
esac
[[ "$(docker info --format '{{.OSType}}')" == linux ]]
[[ "$(git -c safe.directory="$src" -C "$src" rev-parse HEAD)" == "$SOURCE" ]]
[[ "$(git -c safe.directory="$src" -C "$src" rev-parse HEAD^{tree})" == "$TREE" ]]
[[ -z "$(git -c safe.directory="$src" -C "$src" status --porcelain --untracked-files=all)" ]]
[[ "$(sha256sum "$src/Dockerfile.managed" | cut -d' ' -f1)" == "$DOCKERFILE_SHA" ]]
tag="thingspanel/modbus-managed:$VERSION-$TP819_PROJECT-$arch"
private="$(dirname "$out")/private/package-$arch"
mkdir -m 700 -p "$(dirname "$private")"
mkdir -m 700 "$private"
archive="$out/modbus-image-linux-$arch.tar"; proof="$out/build-source.json"; receipt="$out/candidate-image.json"
[[ ! -e "$archive" && ! -e "$proof" && ! -e "$receipt" ]]
if docker image inspect "$tag" >/dev/null 2>&1; then echo 'FAIL candidate tag already exists'; exit 1; fi
# Exact unchanged managed Dockerfile. Fresh runner's resolved base digests taken from actual BuildKit FROM log;
# no raw build logs exported and no deterministic-rebuild claim. The tested tar, not the mutable tag, is the handoff.
if ! DOCKER_BUILDKIT=1 docker build --pull --progress=plain --platform "linux/$arch" --tag "$tag" --file "$src/Dockerfile.managed" "$src" >"$private/build.log" 2>&1; then
  echo 'FAIL exact managed candidate build'; exit 1
fi
docker image inspect "$tag" > "$private/inspect.json"
# Run no application, no network, only runtime UID/GID and installed binary checksum.
docker run --rm --network none --entrypoint /bin/sh "$tag" -c 'set -e; test "$(id -u)" = 65534; test "$(id -g)" = 65534; test -x /app/tp-plugin-modbus; sha256sum /app/tp-plugin-modbus' >"$private/binary.sha256"
docker save -o "$archive" "$tag"
python3 - "$private" "$proof" "$SOURCE" "$TREE" "$DOCKERFILE_SHA" "$VERSION" "$arch" "$tag" <<'PY'
import json,pathlib,re,sys
p=pathlib.Path(sys.argv[1]);out=pathlib.Path(sys.argv[2]);source,tree,df,version,arch,tag=sys.argv[3:]
log=(p/'build.log').read_text(errors='replace'); resolved={}
for name in ('golang:1.26-alpine','alpine:3.23'):
    matches=set(re.findall(r'\bFROM (?:docker\.io/library/)?'+re.escape(name)+r'@(sha256:[0-9a-f]{64})\b',log))
    if len(matches)!=1:raise SystemExit('FAIL exact resolved build base '+name)
    resolved[name]=matches.pop()
line=(p/'binary.sha256').read_text().strip(); match=re.fullmatch(r'([0-9a-f]{64})\s+/app/tp-plugin-modbus',line)
if not match:raise SystemExit('FAIL runtime binary SHA')
out.write_text(json.dumps({'source_commit':source,'source_tree':tree,'dockerfile_sha256':df,'version':version,'image_platform':'linux/'+arch,'tag':tag,'resolved_base_images':resolved,'binary_sha256':match.group(1)},indent=2)+'\n')
PY
python3 "$here/verify_archive.py" "$private/inspect.json" "$archive" "$tag" "$receipt" "$arch" "$proof"
expected=$(docker image inspect "$tag" --format '{{.Id}}')
docker image rm "$tag" >"$private/reload.log" 2>&1
docker load -i "$archive" >>"$private/reload.log" 2>&1
[[ "$(docker image inspect "$tag" --format '{{.Id}}')" == "$expected" ]]
docker image inspect "$tag" > "$private/reloaded-inspect.json"
python3 "$here/verify_archive.py" "$private/reloaded-inspect.json" "$archive" "$tag" "$private/reloaded-receipt.json" "$arch" "$proof"
cmp "$receipt" "$private/reloaded-receipt.json"
echo "PASS exact candidate archive reloaded (Linux/$arch), no signing, no registry push; platform gate separate"
