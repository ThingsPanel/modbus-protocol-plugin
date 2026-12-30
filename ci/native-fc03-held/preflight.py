"""GH-hosted isolated review-branch test pins and guard. No network/side effects on import."""
import os,re,uuid
EXPECTED={'provider_id':'cbe20c74-ef5e-5245-81cd-409ad2832c91','fixture_ip':'172.31.219.80','fixture_port':15020}
def normalized(raw):
 if not isinstance(raw,str) or not raw or raw.strip()!=raw:raise ValueError('raw tenant required')
 try:return str(uuid.UUID(raw))
 except ValueError:return str(uuid.uuid5(uuid.NAMESPACE_OID,'thingspanel/community/tenant/'+raw))
def runtime_guard():
 assert os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('GITHUB_EVENT_NAME')=='push' and os.environ.get('GITHUB_REF')=='refs/heads/sam/tp819-modbus-direct-fc04'
 assert os.environ.get('GITHUB_REPOSITORY')=='ThingsPanel/modbus-protocol-plugin'
 assert os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted' and os.environ.get('RUNNER_OS')=='Linux' and os.environ.get('RUNNER_ARCH')=='X64'
 assert re.fullmatch(r'tp819-ci-[0-9]+-[0-9]+',os.environ.get('TP819_PROJECT',''))
 assert os.geteuid()==0
