#!/usr/bin/env bash
# Private ephemeral synthetic acceptance artifact only. Never upload binary/image/source.
set -Eeuo pipefail
umask 077
CI="$(cd "$(dirname "$0")" && pwd -P)"
[[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REPOSITORY:-}" == ThingsPanel/modbus-protocol-plugin && "${GITHUB_EVENT_NAME:-}" == push && "${GITHUB_REF:-}" == refs/heads/sam/tp819-modbus-direct-fc04 && "${RUNNER_ENVIRONMENT:-}" == github-hosted && "${RUNNER_OS:-}" == Linux && "${RUNNER_ARCH:-}" == X64 && "$(uname -m)" == x86_64 ]]
[[ "${GITHUB_RUN_ID:-}" =~ ^[1-9][0-9]*$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[1-9][0-9]*$ ]]
[[ "${TP819_PROJECT:-}" == "tp819-ci-native-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" || "${TP819_PROJECT:-}" == "tp819-ci-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" ]]
[[ "${RUNNER_TEMP:-}" == /* && "$(docker info --format '{{.OSType}}/{{.Architecture}}')" == linux/x86_64 ]]
[[ "$(go version)" == "go version go1.26.12 linux/amd64" ]]
BASE="$RUNNER_TEMP/$TP819_PROJECT"; WORK="$BASE/private/build"
[[ "${TP819_BUILD_RESULT:-}" == "$BASE/private/build-result.json" ]]
[[ ! -e "$WORK" && ! -e "$TP819_BUILD_RESULT" && ! -L "$BASE" && ! -L "$BASE/private" ]]
mkdir -m 700 -p "$BASE" "$BASE/private" "$WORK"; chmod 700 "$WORK"
S="$WORK/corresponding-source"; mkdir -m 700 "$S" "$S/modbus" "$S/sdk" "$S/notices" "$S/runtime-apks"
tag="tp819-private-modbus-native-lab:amd64-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
# No authenticated source fetch. Never use a workflow checkout as production source.
fetch_source(){
 local dest="$1" url="$2" rev="$3" tree="$4"; local tmp="$WORK/source-$(basename "$dest")"
 git init -q "$tmp"
 git -C "$tmp" -c credential.helper= -c http.extraHeader= fetch --depth=1 --no-tags "$url" "$rev"
 [[ "$(git -C "$tmp" rev-parse FETCH_HEAD)" == "$rev" && "$(git -C "$tmp" show -s --format=%T FETCH_HEAD)" == "$tree" ]]
 git -C "$tmp" archive FETCH_HEAD | tar -xf - -C "$dest"
}
fetch_source "$S/modbus" https://github.com/ThingsPanel/modbus-protocol-plugin.git a5c8f1f49f5a2acd2a97b566e412f71ddf92fcd6 87175c9d2487f9944edc8f0c84ca2ca14d56a7f2
fetch_source "$S/sdk" https://github.com/ThingsPanel/tp-protocol-sdk-go.git 6dff0182e239e5dc4a010d1a781b5ba1831f1dde 079c0fc9692e5d2f7371d398f16e27ae12523d92
cp "$CI/Dockerfile.private-lab" "$S/"; cp "$CI/context.dockerignore" "$S/.dockerignore"
# Unauthenticated public Go module proxy/sumdb only; no direct fallback.
export GOPATH="$WORK/gopath" GOMODCACHE="$WORK/gomodcache" GOCACHE="$WORK/gocache" GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org GOTOOLCHAIN=local GOPRIVATE= GONOSUMDB= GONOPROXY= GOWORK=off GOFLAGS=
cd "$S/modbus"
go mod edit -replace=github.com/ThingsPanel/tp-protocol-sdk-go=../sdk -droprequire=github.com/go-basic/uuid
sed -i '/^github.com\/go-basic\/uuid /d' go.sum
go mod download > "$WORK/module-download.log" 2>&1
go mod verify > "$WORK/module-verify.log" 2>&1
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go list -mod=mod -deps -f '{{if .Module}}{{.Module.Path}}@{{.Module.Version}}|{{.Module.Dir}}{{end}}' . | sed '/^$/d' | sort -u > "$WORK/modules.txt"
go mod vendor > "$WORK/vendor.log" 2>&1
GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go list -mod=vendor -deps -f '{{if .Module}}{{.Module.Path}}@{{.Module.Version}}{{end}}' . | sed '/^$/d' | sort -u > "$WORK/linked.txt"
python3 "$CI/build-verify.py" source "$CI/pins.json" "$WORK"
cd "$WORK"
# Exact pinned public base references, empty Docker config (no login).
mkdir -m 700 "$WORK/anonymous-docker"
export DOCKER_CONFIG="$WORK/anonymous-docker"
unset DOCKER_AUTH_CONFIG
go_ref=docker.io/library/golang@sha256:4d2cf55d41880773be5cf6ad35fbdd53d3555d44e476a7892594482eac973bbe
alpine_ref=docker.io/library/alpine@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2
docker pull --platform linux/amd64 "$go_ref" > "$WORK/go-pull.log" 2>&1
docker pull --platform linux/amd64 "$alpine_ref" > "$WORK/alpine-pull.log" 2>&1
docker image inspect "$go_ref" > "$WORK/go-base-inspect.json"
docker image inspect "$alpine_ref" > "$WORK/alpine-base-inspect.json"
curl -fsS --proto '=https' --max-time 60 https://dl-cdn.alpinelinux.org/alpine/v3.23/main/x86_64/ca-certificates-20261020-r0.apk -o "$S/runtime-apks/ca-certificates-20261020-r0.apk"
python3 "$CI/build-verify.py" bases "$CI/pins.json" "$WORK"
# All candidate build steps offline. No global host networking, no registry output.
if docker image inspect "$tag" >/dev/null 2>&1;then exit 2;fi
DOCKER_BUILDKIT=1 docker build --network none --pull=false --platform linux/amd64 -f "$S/Dockerfile.private-lab" -t "$tag" "$S" > "$WORK/build.log" 2>&1
docker image inspect "$tag" > "$WORK/image-inspect.json"
mkdir -m 700 "$WORK/readback"
cid=$(docker create --network none --read-only --cap-drop ALL --security-opt no-new-privileges "$tag")
trap 'docker rm "$cid" >/dev/null 2>&1 || true' EXIT
docker cp "$cid:/app" "$WORK/readback/app"
docker cp "$cid:/licenses" "$WORK/readback/licenses"
docker cp "$cid:/etc/ssl/certs/ca-certificates.crt" "$WORK/readback/ca-certificates.crt"
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --entrypoint /bin/sh "$tag" -c 'set -eu; test "$(id -u)" = 65534; test "$(id -g)" = 65534; test -x /app/tp-plugin-modbus; test -r /licenses/modules/notice-manifest.json; test -r /etc/ssl/certs/ca-certificates.crt' > "$WORK/rootless.log" 2>&1
go version -m "$WORK/readback/app/tp-plugin-modbus" > "$WORK/go-build-info.txt"
docker image save -o "$WORK/raw-image.tar" "$tag"
python3 "$CI/build-verify.py" image "$CI/pins.json" "$WORK" "$tag"
docker load -i "$WORK/private-managed-amd64.tar" > "$WORK/reload.log" 2>&1
docker image inspect "$tag" > "$WORK/reloaded-image.json"
python3 "$CI/build-verify.py" result "$CI/pins.json" "$WORK" "$tag" "$TP819_BUILD_RESULT"
# User-facing artifact must contain only sanitized acceptance receipt, never this source/image/result.
