"""Read actual official broker scope generated from owned runtime, never write it."""
import pathlib,os,sys,json
from preflight import runtime_guard
runtime_guard()
root=pathlib.Path(os.environ['TP819_LAB_DIR']);base=pathlib.Path(os.environ['TP819_LAB_PRIVATE_DIR'])
owner=json.loads((base/'private-role/owners.private.json').read_text())['owner']['raw_tenant']
env=dict(line.split('=',1) for line in (root/'.env').read_text().splitlines() if '=' in line and not line.startswith('#'))
services=json.loads((root/'config/native/broker/services.json').read_text())
match=[s for s in services if s.get('username')==env['TP_MODBUS_MQTT_USER']]
assert len(match)==1;s=match[0]
assert s['allowed_client_ids']==['modbus-managed'] and s['allow_any_client_id'] is False and s['plugin_socket'] is True
if sys.argv[1]=='active':
 st=json.loads((base/'managed-state.json').read_text());assert s['allowed_device_ids']==[st['device']] and s['allowed_tenant_ids']==[owner]
elif sys.argv[1]=='empty':
 assert s['allowed_device_ids']==[] and s['allowed_tenant_ids']==[]
else:raise SystemExit('invalid scope proof phase')
print('PASS GATE stock managed broker scope exact active or empty per owner and client')
