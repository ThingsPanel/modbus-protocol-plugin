#!/usr/bin/env bash
# Exact review-branch push candidate on a disposable GitHub-hosted engine.
set -Eeuo pipefail
umask 077
CI="$(cd "$(dirname "$0")" && pwd -P)"
[[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_EVENT_NAME:-}" == push && "${GITHUB_REF:-}" == refs/heads/sam/tp819-modbus-direct-fc04 && "${GITHUB_REPOSITORY:-}" == ThingsPanel/modbus-protocol-plugin && "${RUNNER_ENVIRONMENT:-}" == github-hosted && "${RUNNER_OS:-}" == Linux && "${RUNNER_ARCH:-}" == X64 && "$(uname -m)" == x86_64 && "$EUID" == 0 ]]
[[ "$GITHUB_RUN_ID" =~ ^[1-9][0-9]*$ && "$GITHUB_RUN_ATTEMPT" =~ ^[1-9][0-9]*$ && "$RUNNER_TEMP" == /* ]]
export TP819_PROJECT="tp819-ci-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
BASE="$RUNNER_TEMP/$TP819_PROJECT"
export TP819_LAB_DIR="$BASE/lab" TP819_LAB_PRIVATE_DIR="$BASE/private" TP819_BUILD_RESULT="$BASE/private/build-result.json" TP819_CE_SOURCE="$BASE/private/ce-source"
export TP819_EVIDENCE="$RUNNER_TEMP/$TP819_PROJECT-receipt"
[[ ! -e "$BASE" && ! -e "$TP819_EVIDENCE" ]]
# Actual daemon gate: no existing containers of any project before our job.
[[ "$(docker info --format '{{.OSType}}/{{.Architecture}}')" == linux/x86_64 && -z "$(docker ps -aq)" ]]
mkdir -m 700 -p "$TP819_LAB_DIR" "$BASE/private" "$TP819_EVIDENCE"
E="$TP819_EVIDENCE/acceptance.txt"; : > "$E"; STAGE=initialization
note(){ printf '%s\n' "$*" | tee -a "$E"; }
step(){ STAGE="$1"; shift; note "START $STAGE"; if "$@" > "$BASE/private/$STAGE.log" 2>&1; then note "PASS $STAGE"; grep -E '^PASS GATE [A-Za-z0-9 ,./_-]+$' "$BASE/private/$STAGE.log" >> "$E" || true; else
 rc=$?
 if [[ "$STAGE" == native-component-migration-readback ]];then
  grep -E '^FAIL NATIVE MIGRATION GATE (empty-devices|empty-provider-catalog|no-duplicate-installer-ledger|metadata42-ledger|component-ledger-present|native-binding-ledger-size|identity-ledger-size|shipped-(26|27|31)-source|component-ledger-(26|27|31)|native-model-columns|native-model-constraints|market-binding-table|reservation-columns|reservation-constraints|identity-fence|empty-reservations)$' "$BASE/private/$STAGE.log" >> "$E" || true
 fi
 if [[ "$STAGE" == actual-bind ]];then
  grep -E '^(START|PASS|FAIL) BIND GATE (zero-prebind-wire|create-model|publish-model|create-template|create-inactive-device|inactive-wire-quiet|foreign-detail-denial|owner-inactive-readback|foreign-activation-denial|owner-activation-receipt|stock-operation-readback|actual-active-device-readback|actual-community-projection)$' "$BASE/private/$STAGE.log" >> "$E" || true
 fi
 return "$rc"
 fi; }
finish(){
 rc=$?;set +e
 ((rc==0)) || note "FAIL $STAGE exit=$rc; private logs withheld"
 # Managed candidate exact recorded CID only.
 if [[ -f "$BASE/private/managed-state.json" && -f "$TP819_BUILD_RESULT" ]];then
 python3 - "$BASE/private/managed-state.json" "$TP819_BUILD_RESULT" <<'PY' >/dev/null 2>&1
import json,sys,re,os,subprocess
s=json.load(open(sys.argv[1]));b=json.load(open(sys.argv[2]));cid=s.get('cid','')
assert re.fullmatch('[0-9a-f]{64}',cid)
x=json.loads(subprocess.check_output(['docker','inspect',cid]))[0]
assert x['Image']==b['image_id'] and os.environ['TP819_PROJECT']+'_thingspanel_network' in x['NetworkSettings']['Networks']
subprocess.run(['docker','rm','-f',cid],check=True)
PY
 fi
 docker rm -f "$TP819_PROJECT-simulator" "tp-agent-$TP819_PROJECT" >/dev/null 2>&1 || true
 if [[ -f "$TP819_LAB_DIR/docker-compose.yml" && -f "$TP819_LAB_DIR/.env" ]];then (cd "$TP819_LAB_DIR"; docker compose down --volumes --remove-orphans) >/dev/null 2>&1 || true;fi
 if running=$(docker ps -q --filter "network=$TP819_PROJECT"_thingspanel_network 2>/dev/null) && [[ -z "$running" ]];then
 if [[ -f "$BASE/private/peer-fence.json" ]];then
 python3 - "$BASE/private/peer-fence.json" <<'PY' >/dev/null 2>&1
import json,sys,subprocess
p=json.load(open(sys.argv[1]));base=['iptables','--wait','10'];j=['DOCKER-USER','-s',p['source'],'-m','comment','--comment',p['tag'],'-j',p['chain']]
if subprocess.run(base+['-C']+j).returncode==0:subprocess.run(base+['-D']+j,check=True)
subprocess.run(base+['-F',p['chain']],check=True);subprocess.run(base+['-X',p['chain']],check=True)
PY
 fi
 if [[ -f "$BASE/private/egress-gate" ]];then iptables -D DOCKER-USER -s 172.31.219.0/24 ! -d 172.31.219.0/24 -m comment --comment "$TP819_PROJECT-modbus-only" -j REJECT >/dev/null 2>&1 || true;fi
 fi
 # Runner itself is disposable; never upload source, candidate archive, private logs or credentials.
 if [[ -f "$TP819_BUILD_RESULT" ]];then
  tag=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["tag"])' "$TP819_BUILD_RESULT") || true
  [[ "$tag" != "tp819-private-modbus-native-lab:amd64-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT" ]] || docker image rm "$tag" >/dev/null 2>&1 || true
 fi
 rm -rf -- "$BASE"
 exit "$rc"
}
trap finish EXIT
note 'Private CI only: actual local AMD64 Modbus mixed FC03/FC04 fixture; no release, distribution, real hardware or stock-default opt-in claim'
step private-candidate-build bash "$CI/hosted-build/build-private.sh"
DIGEST=$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));assert d["fixture_semver"]=="0.0.2";print(d["local_provider_artifact_digest"])' "$TP819_BUILD_RESULT")
[[ "$DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]]
note "Private artifact digest $DIGEST"
# Exact historical stock bootstrap from already proven official harness; all frontend/API ports loopback.
source "$CI/official_stock_prefix.sh"
STAGE=ce-source
git init -q "$TP819_CE_SOURCE"
step fetch-official-ce git -C "$TP819_CE_SOURCE" -c credential.helper= -c http.extraHeader= fetch --depth=1 https://github.com/ThingsPanel/thingspanel-backend-community.git 333504939eac3723af937ed5e5171f3ecc3a0dc1
[[ "$(git -C "$TP819_CE_SOURCE" rev-parse FETCH_HEAD)" == 333504939eac3723af937ed5e5171f3ecc3a0dc1 ]]
git -C "$TP819_CE_SOURCE" checkout -q --detach FETCH_HEAD
step native-component-migration-readback python3 "$CI/native-optin.py" verify-startup
step dedicated-roles python3 "$CI/provision-isolated-roles.py" "$BASE/private"
step actual-role-scope python3 "$CI/verify-roles.py"
step owner-setup python3 "$CI/owner-api.py" setup
step native-owner-wiring python3 "$CI/native-optin.py" wiring
step start-native-optin docker compose up -d --pull never --no-deps --force-recreate --wait --wait-timeout 180 encore-api
# Independently accepted PR77 (installer main 816648d7); exact one-line overlay
# on this disposable historical stock frontend only. Never change release/default.
STAGE=private-stock-receipt-route-overlay
python3 - "$BASE/private/installer-source" <<'PYROUTE'
import pathlib, subprocess, sys
p=pathlib.Path('niginx.conf')
baseline=subprocess.check_output(['git','-C',sys.argv[1],'show','a2c8b50b8caea78b704056494ee2a0445151c03b:niginx.conf'])
assert p.read_bytes()==baseline
old=b'|connection-providers|device-configurations|configurable-devices)(/|$)'
new=b'|connection-providers|device-configurations|configurable-devices|metadata-operations)(/|$)'
assert baseline.count(old)==1 and new not in baseline
# In-place write preserves the exact private bind mount inode.
p.write_bytes(baseline.replace(old,new))
PYROUTE
step private-receipt-route-syntax docker compose exec -T frontend nginx -t
STAGE=private-receipt-route-mounted-bytes
actual=$(docker compose exec -T frontend sha256sum /etc/nginx/nginx.conf | awk '{print $1}')
[[ "$actual" == "$(sha256sum niginx.conf | awk '{print $1}')" ]]
note 'PASS exact verified PR77 one-line receipt route overlay on disposable stock frontend'
step restart-native-proxy docker compose restart frontend
step verify-native-stack python3 config/native/prepare.py --verify
STAGE=provider-build
test "$(sha256sum "$TP819_CE_SOURCE/deploy/modbus-native-sync/manifests/standalone.json" | cut -d' ' -f1)" = 4ce2017b34d2afb56764db806fde5cc20f6e5b1102b1f9d8ee5e5b85698593c5
# Exact reviewed private schema overlay only; original source/ordinary publisher is pinned.
STAGE=private-fc04-provider-overlay
python3 - "$TP819_CE_SOURCE/deploy/modbus-native-sync/manifests/standalone.json" "$CI/standalone-fc03-fc04.REVIEW-ONLY.json" <<'PYSCHEMA'
import hashlib,json,pathlib,sys
p,c=map(pathlib.Path,sys.argv[1:]); original=p.read_bytes(); candidate=c.read_bytes()
assert hashlib.sha256(original).hexdigest()=='4ce2017b34d2afb56764db806fde5cc20f6e5b1102b1f9d8ee5e5b85698593c5'
assert hashlib.sha256(candidate).hexdigest()=='8fa357b47dcf6e0de724c1ba37ddda9cadd22d6ba05bcb626a0dc154cf61bc52'
a,b=map(json.loads,(original,candidate))
field=b['configurationSchema']['properties']['CommandRawList']['items']['properties']['FunctionCode']
assert field['enum']==[3,4] and field['default']==3
field['enum']=[3]
assert a==b
p.write_bytes(candidate)
PYSCHEMA
note 'PASS exact private standalone FC03/04 schema overlay; gateway/subdevice unchanged and unused'
(cd "$TP819_CE_SOURCE/deploy/modbus-native-sync"; step provider-build env GOOS=linux GOARCH=amd64 CGO_ENABLED=0 GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org GOTOOLCHAIN=local python3 build-publisher.py -o "$BASE/private/publisher")
# Actual official immutable three provider schemas; no arbitrary manifest mutation.
step publisher-validate "$BASE/private/publisher" --publish-once MODBUS_TCP --version 0.0.2 --digest "$DIGEST" --validate-only
python3 - "$BASE/private/publisher-validate.log" "$DIGEST" <<'PY'
import json,sys
a=[json.loads(s) for s in open(sys.argv[1])];h=sys.argv[2][7:]
expected=[('3f41bb79-ca23-52ac-85e7-45c5f0ec3f7c','gateway','2523e3583577f33908ea13803f0fb804514d78d1ca038e5e5b20dc924d986792'),('d992483c-0bdd-5425-ba0e-c33014c4d3c7','subdevice','fc3714a81cf5b87663d703bff554f062486c3f9a943ab6510f4fe8bf90b7b6d5'),('cbe20c74-ef5e-5245-81cd-409ad2832c91','standalone','0b1b1e589cf9b9ee5b7adc4ad1c3381039b455c18eb55721554b3d7952430511')]
assert len(a)==3
for r,(pid,kind,sha) in zip(a,expected):assert r['providerId']==pid and r['deviceKinds']==[kind] and r['protocols']==['MODBUS_TCP'] and r['version']=='0.0.2+'+h and r['schemaDigest']==sha
PY
STAGE=provider-publication
test "$(docker compose exec -T postgres psql -X -At -U postgres -d connector_runtime -c 'SELECT count(*) FROM provider_releases')" = 0
test "$(docker compose exec -T postgres psql -X -At -U postgres -d connector_runtime -c 'SELECT count(*) FROM provider_publication_events')" = 0
step publisher-actual docker run --rm --network "${TP819_PROJECT}_thingspanel_network" --read-only --cap-drop ALL --security-opt no-new-privileges --mount "type=bind,src=$BASE/private/publisher,dst=/publisher,readonly" --mount "type=bind,src=$BASE/private/private-role/publisher.dsn,dst=/run/secrets/tcp-publisher,readonly" alpine@sha256:469c9ea410b9215eaee7976ba6c0639039b444be8e5d638f7abbada189971eb2 /publisher --publish-once MODBUS_TCP --version 0.0.2 --digest "$DIGEST" --dsn-file /run/secrets/tcp-publisher
cmp "$BASE/private/publisher-validate.log" "$BASE/private/publisher-actual.log"
test "$(docker compose exec -T postgres psql -X -At -U postgres -d connector_runtime -c 'SELECT count(*) FROM provider_releases')" = 3
test "$(docker compose exec -T postgres psql -X -At -U postgres -d connector_runtime -c 'SELECT count(*) FROM provider_publication_events')" = 3
# Temp publisher credential no longer usable, do not print or use it again.
docker compose exec -T postgres psql -X -qAt -U postgres -d postgres -v ON_ERROR_STOP=1 -c 'ALTER ROLE tp819_native_pub_modbus_tcp NOLOGIN' >/dev/null
rm -f "$BASE/private/private-role/publisher.dsn" "$BASE/private/private-role/publisher.pgpass"
step owner-provider-read python3 "$CI/owner-api.py" native
note 'PASS GATE actual private provider publication three official rows/events, standalone sole allowlisted'
STAGE=fixture
# Egress fence before fixture/plugin ever start. No external or live device network.
iptables -I DOCKER-USER -s 172.31.219.0/24 ! -d 172.31.219.0/24 -m comment --comment "$TP819_PROJECT-modbus-only" -j REJECT
touch "$BASE/private/egress-gate"
iptables -C DOCKER-USER -s 172.31.219.0/24 ! -d 172.31.219.0/24 -m comment --comment "$TP819_PROJECT-modbus-only" -j REJECT
mkdir -m700 "$BASE/private/fixture"
printf '{"3":123,"4":789}' > "$BASE/private/fixture/value.json";chmod 600 "$BASE/private/fixture/value.json"
chown -R 65534:65534 "$BASE/private/fixture"
step fixture-image docker pull --platform linux/amd64 python@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
step fixture-start docker run -d --name "$TP819_PROJECT-simulator" --network "$TP819_PROJECT"_thingspanel_network --ip 172.31.219.80 --read-only --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges -e TP819_PROJECT="$TP819_PROJECT" --mount "type=bind,src=$CI,dst=/code,readonly" --mount "type=bind,src=$BASE/private/fixture,dst=/fixture" python@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc python -B /code/fixture.py --disposable-project "$TP819_PROJECT" --private-dir /fixture --mixed
# Actual pinned stock Agent; only private test catalog and ephemeral signer, never official signature.
STAGE=lab-catalog
python3 - "$BASE/private/catalog-entry.json" <<'PY'
import json,sys,os
b=json.load(open(os.environ['TP819_BUILD_RESULT']));s=json.load(open('plugins/connectors/catalog-linux-amd64.json'));e=next(x for x in s['plugins'] if x['id']=='modbus')
owner=json.load(open(os.environ['TP819_LAB_PRIVATE_DIR']+'/private-role/owners.private.json'))['owner']
# Closed known stock schema; reject image_ref/tag/repository or unexpected runtime fields.
allowed={'description','display_name','entrypoint','env','env_from_stack','health','id','identity','image_archive_sha256','image_id','image_platform','installer_commit','kind','platform','source_commit','version'}
assert set(e)==allowed and e['entrypoint']=='/app/tp-plugin-modbus' and e['platform']['service_identifier']=='MODBUS'
e.pop('installer_commit');e['image_id']=b['image_id'];e['image_archive_sha256']=b['image_archive_sha256'];e['image_platform']='linux/amd64';e['version']='0.0.2'
e['source_commit']=b['source_commit'];e['description']='Private synthetic mixed FC03/FC04 lab test only; not official release'
e['env']+=['MODBUS_DIRECT_NATIVE_ADDRESS=http://encore-api:14000','MODBUS_DIRECT_NATIVE_TENANTS='+owner['native_tenant']]
assert e['env_from_stack']['MODBUS_DIRECT_ALLOWED_TARGETS']=='TP_MODBUS_DIRECT_ALLOWED_TARGETS' and not any(k in e for k in ('image_ref','image_tag','repository','delivery'))
json.dump(e,open(sys.argv[1],'w'))
PY
step lab-signing-key openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$BASE/private/trust/lab-only-key.pem"
step lab-public-root openssl pkey -in "$BASE/private/trust/lab-only-key.pem" -pubout -out "$BASE/private/trust/lab-only-root.pem"
step lab-sign-catalog python3 tools/plugin_catalog.py publish --key "$BASE/private/trust/lab-only-key.pem" --out "$BASE/private/catalog" --version "$TP819_PROJECT" --plugin-file "$BASE/private/catalog-entry.json"
step lab-verify-catalog python3 tools/plugin_catalog.py verify --trust-root "$BASE/private/trust/lab-only-root.pem" --catalog "$BASE/private/catalog/plugin-catalog.json"
step actual-official-agent python3 tools/agent_host.py up --stack-dir "$PWD" --agent-dir "$PWD/.tp-agent" --agent-bin "$BASE/private/tp-agent-linux-amd64" --catalog "$BASE/private/catalog/plugin-catalog.json" --trust-root "$BASE/private/trust/lab-only-root.pem" --agent-image 'registry.cn-hangzhou.aliyuncs.com/thingspanel/thingspanel-go@sha256:eb1409e8804845420f634a74c314ffc6debd580e52c19d4e6ce8cb8d8e7b0281' --network "${TP819_PROJECT}_thingspanel_network" --defer-scope-watcher
step actual-install python3 "$CI/owner-lifecycle.py" install
step exact-peer-fence python3 "$CI/peer-fence.py"
step scope-before-device python3 tools/scope_sync.py once --stack-dir "$PWD"
step verify-empty-scope python3 "$CI/scope-proof.py" empty
step actual-bind python3 "$CI/owner-lifecycle.py" bind
step scope-after-device python3 tools/scope_sync.py once --stack-dir "$PWD"
step verify-active-exact-scope python3 "$CI/scope-proof.py" active
step actual-native-read python3 "$CI/owner-lifecycle.py" read
step actual-owner-disable python3 "$CI/owner-lifecycle.py" disable
step scope-after-disable python3 tools/scope_sync.py once --stack-dir "$PWD"
step verify-revoked-scope python3 "$CI/scope-proof.py" empty
step disabled-quiet python3 "$CI/owner-lifecycle.py" quiet
# Restart only previously inspected exact local candidate, preserving normal identity/lease.
CID=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["cid"])' "$BASE/private/managed-state.json");[[ "$CID" =~ ^[0-9a-f]{64}$ ]]
[[ "$(docker inspect "$CID" --format '{{.Image}}')" == "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["image_id"])' "$TP819_BUILD_RESULT")" ]]
step exact-synthetic-restart docker restart "$CID"
expected_ip=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["source"])' "$BASE/private/peer-fence.json"); if [[ "$(docker inspect "$CID" --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}')" != "$expected_ip" ]]; then docker stop "$CID" >/dev/null; exit 2; fi
step disabled-quiet-after-restart python3 "$CI/owner-lifecycle.py" quiet
note 'PASS private synthetic mixed FC03/FC04 native opt-in platform lifecycle only; no real device/public artifact/default change'
