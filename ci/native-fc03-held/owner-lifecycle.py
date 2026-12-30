"""Exact owner lifecycle in dedicated GitHub-hosted lab. No direct seed/ACK/write command.
Only actual managed plugin can create configuration application receipt."""
import datetime as dt, hashlib, json, os, pathlib, re, runpy, subprocess, sys, time, uuid
from contextlib import contextmanager
from preflight import runtime_guard,normalized,EXPECTED
from owner_contract import *
runtime_guard()
base=pathlib.Path(os.environ['TP819_LAB_PRIVATE_DIR'])
project=os.environ['TP819_PROJECT']
api=runpy.run_path(str(pathlib.Path(__file__).with_name('owner-api.py')))
call=api['call']; BASE=api['BASE'];NATIVE=api['NATIVE']
owners=json.loads((base/'private-role/owners.private.json').read_text())
admin=owners['admin']['token'];own=owners['owner']['token'];foreign=owners['foreign']['token']
raw=owners['owner']['raw_tenant'];build=json.loads(pathlib.Path(os.environ['TP819_BUILD_RESULT']).read_text());digest=build['image_archive_sha256']
provider=[json.loads(s) for s in (base/'publisher-actual.log').read_text().splitlines() if s.strip()][-1]
assert provider['providerId']==EXPECTED['provider_id'] and provider['schemaDigest']=='0b1b1e589cf9b9ee5b7adc4ad1c3381039b455c18eb55721554b3d7952430511'
provider_pin(provider,digest,'0.0.2')
statepath=base/'managed-state.json'; counters=base/'fixture/counters.json'
def save(st):
 tmp=statepath.with_suffix('.tmp')
 with tmp.open('w') as f:json.dump(st,f)
 tmp.chmod(0o600);tmp.replace(statepath)
def load():return json.loads(statepath.read_text())
def native(method,path,body=None,expect=200,headers=None,token=own,query=None,raw_response=False):
 return call(NATIVE,method,path,token,body,query,expect,True,headers,raw_response)
def key():return {'Idempotency-Key':'tp819-'+uuid.uuid4().hex}
def get(path):return native('GET',path)
def wait(label,fn,seconds=120):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  result=fn()
  if result:return result
  time.sleep(2)
 raise SystemExit('HOLD '+label+' timed out')
def read_counts():
 data=json.loads(counters.read_text());assert data['reject_count']==0,'unexpected fixture function/range or malformed traffic'
 counts=data['counts'];assert set(counts)=={'3','4'} and all(type(v) is int and v>=0 for v in counts.values()) and sum(counts.values())==data['read_count']
 return counts
def read_count():return sum(read_counts().values())
def assert_quiet(seconds=15):
 prior=read_counts();time.sleep(seconds);assert read_counts()==prior
def ro_sql(db,statement):
 # Only read-only verification from actual lab-owned database, no plugin identity seed/ACK.
 p=subprocess.run(['docker','compose','exec','-T','postgres','psql','-X','-qAt','-U','postgres','-d',db,'-v','ON_ERROR_STOP=1'],input=('BEGIN READ ONLY;\n'+statement+';\nCOMMIT;').encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=20)
 return p.stdout.decode().strip()
phase=sys.argv[1]
if phase=='install':
 entries=call(BASE,'GET','/api/v1/plugin/catalog',admin)
 found=[e for e in entries if e['id']=='modbus']
 assert len(found)==1 and found[0]['version']=='0.0.2' and not found[0].get('installation')
 row=call(BASE,'POST','/api/v1/plugin/installs',admin,{'plugin_id':'modbus','config':{}},extra=key())
 iid=row['id']
 def ready():
  r=call(BASE,'GET','/api/v1/plugin/installs/'+iid,admin)
  if r.get('state')=='error':raise SystemExit('HOLD actual plugin installation error')
  if r.get('state')=='enabled' and r.get('health')=='ok':return r
  # Stock scope watcher grants the managed MQTT account while installing; no hand-created identity.
  subprocess.run(['python3','tools/scope_sync.py','once','--stack-dir',os.environ['TP819_LAB_DIR']],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=120)
  return None
 row=wait('managed installation',ready,300)
 led=json.loads(subprocess.check_output(['docker','exec','tp-agent-'+project,'cat','/run/agent/state/state.json.activation']))
 cid=led['instances']['modbus']['container_id'];assert re.fullmatch('[0-9a-f]{64}',cid)
 x=json.loads(subprocess.check_output(['docker','inspect',cid]))[0]
 assert x['Image']==build['image_id'] and x['State']['Running'] and x['Config']['User']=='65534:65534'
 assert x['HostConfig']['ReadonlyRootfs'] and 'ALL' in x['HostConfig']['CapDrop'] and not x['Mounts']
 assert not x['HostConfig'].get('PortBindings') and set(x['NetworkSettings']['Networks'])=={project+'_thingspanel_network'}
 env=dict(v.split('=',1) for v in x['Config']['Env'] if '=' in v)
 assert env.get('MODBUS_THINGSPANEL_MANAGED')=='true' and env.get('MODBUS_THINGSPANEL_ADDRESS')=='http://backend:9999'
 assert env.get('MODBUS_DIRECT_NATIVE_ADDRESS')=='http://encore-api:14000' and env.get('MODBUS_DIRECT_NATIVE_TENANTS')==normalized(raw)
 assert env.get('MODBUS_DIRECT_ALLOWED_TARGETS')=='172.31.219.80:15020' and env.get('MODBUS_THINGSPANEL_TOKEN')
 save({'iid':iid,'cid':cid})
 print('PASS GATE managed exact private image actual native identity and rootless isolated runtime')
elif phase=='bind':
 @contextmanager
 def bind_gate(label):
  print('START BIND GATE '+label,flush=True)
  try:yield
  except (Exception,SystemExit):
   print('FAIL BIND GATE '+label,flush=True)
   raise SystemExit(1) from None
  print('PASS BIND GATE '+label,flush=True)
 with bind_gate('zero-prebind-wire'):
  st=load();assert read_count()==0;assert_quiet();assert read_count()==0
 name='tp819-mixed-lab'
 with bind_gate('create-model'):
  created=native('POST','/api/v2/thing-model-commands/create',mixed_model_request(name),headers=key())
 with bind_gate('publish-model'):
  published=native('POST','/api/v2/thing-model-commands/publish',publish_request(created),headers=key())
 with bind_gate('create-template'):
  _,_,response=native('POST','/api/v2/device-access-templates',mixed_template_request(name,published,provider,digest,'0.0.2'),expect=(200,201),headers=key(),raw_response=True)
  template=envelope(response)
 with bind_gate('create-inactive-device'):
  _,_,response=native('POST','/api/v2/devices',device_request(name,template,raw),expect=(200,201),headers=key(),raw_response=True)
  device=envelope(response);did=inactive_device(device,raw,template['id'])
  st.update({'device':did,'template':template['id'],'model':published['modelID']});save(st)
 with bind_gate('inactive-wire-quiet'):
  assert read_count()==0;assert_quiet();assert read_count()==0
 with bind_gate('foreign-detail-denial'):
  assert native('GET','/api/v2/devices/'+did,token=foreign,expect=(403,404),raw_response=True)[0] in (403,404)
 with bind_gate('owner-inactive-readback'):
  d=get('/api/v2/devices/'+did)
  assert inactive_device(d,raw,template['id'])==did
 with bind_gate('foreign-activation-denial'):
  native('POST','/api/v2/devices/'+did+'/activations',activation_request(d,raw,did),token=foreign,expect=(403,404),headers=key(),raw_response=True)
  assert read_count()==0
 with bind_gate('owner-activation-receipt'):
  status,h,body=native('POST','/api/v2/devices/'+did+'/activations',activation_request(d,raw,did),expect=202,headers=key(),raw_response=True)
  op=operation_id(status,h.get('Location') or h.get('location'),body,raw,did);st['operation']=op;save(st)
 # The official frontend Nginx v1.4.10 currently does not route metadata-operations
 # to Encore. Keep the genuine stock owner path; do not bypass this platform gap.
 last_refresh=[0.0]
 def accepted():
  if time.monotonic()-last_refresh[0]>=10:
   subprocess.run(['python3','tools/scope_sync.py','once','--stack-dir',os.environ['TP819_LAB_DIR']],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=25)
   last_refresh[0]=time.monotonic()
  x=get('/api/v2/metadata-operations/'+op)
  if x.get('state')=='failed':raise SystemExit('HOLD actual activation operation failed')
  return x if x.get('state')=='succeeded' else None
 with bind_gate('stock-operation-readback'):
  x=wait('native application receipt',accepted,180)
 with bind_gate('actual-active-device-readback'):
  active_after_receipt(x,get('/api/v2/devices/'+did),raw,did,op)
 with bind_gate('actual-community-projection'):
  assert ro_sql('ThingsPanel',f"SELECT count(*) FROM devices WHERE id='{ident(did)}' AND tenant_id='{raw}' AND activate_flag='active' AND additional_info->>'nativePluginDeployment'='{project}'")=='1'
 print('PASS GATE zero pre-bind wire foreign denial and actual owner activation application receipt')
elif phase=='read':
 st=load();did=st['device']
 # Stock latest-telemetry is only one globally newest row; use the documented
 # owner current readings page to verify two simultaneous identifiers.
 current_query={'kind':'telemetry','latestOnly':'true'}
 path='/api/v2/devices/'+did+'/readings'
 def latest(expected):
  x=native('GET',path,query=current_query)
  try:return mixed_current(x,did,expected)
  except (KeyError,ValueError,TypeError):return None
 initial={'holding_value':123,'input_value':789};changed={'holding_value':456,'input_value':1011}
 first=wait('both actual native current readings',lambda:latest(initial),180)
 before=read_counts();assert all(v>0 for v in before.values())
 p=base/'fixture/value.json';tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps({'3':456,'4':1011}));tmp.chmod(0o600);os.chown(tmp,65534,65534);tmp.replace(p)
 second=wait('both changed actual native current readings',lambda:latest(changed),90)
 after=read_counts();assert all(after[k]>before[k] for k in before)
 assert all(second[k]>first[k] for k in first)
 end=dt.datetime.now(dt.timezone.utc);start=end-dt.timedelta(minutes=10)
 for identifier in initial:
  q={'kind':'telemetry','identifier':identifier,'from':start.isoformat(),'to':(end+dt.timedelta(seconds=2)).isoformat()}
  def history():
   _,_,body=native('GET',path,query=q,raw_response=True)
   try:return mixed_history(body,did,{initial[identifier],changed[identifier]},identifier)
   except (KeyError,ValueError):return None
  seen=wait('actual native history per identifier',history,90)
  assert seen[initial[identifier]]<seen[changed[identifier]]
  native('GET',path,token=foreign,query=q,expect=(403,404),raw_response=True)
  native('GET',path,token=None,query=q,expect=401,raw_response=True)
 wait('native online state',lambda:get('/api/v2/devices/'+did+'/runtime-state').get('connectivity')=='online',90)
 for route,query in [('latest-telemetry',None),('readings',current_query),('runtime-state',None)]:
  native('GET','/api/v2/devices/'+did+'/'+route,token=foreign,query=query,expect=(403,404),raw_response=True)
  native('GET','/api/v2/devices/'+did+'/'+route,token=None,query=query,expect=401,raw_response=True)
 print('PASS GATE actual mixed FC03 FC04 separate wire counters current history connectivity and owner only')
elif phase=='disable':
 st=load();did=st['device'];d=get('/api/v2/devices/'+did)
 _,headers,body=native('GET','/api/v2/devices/'+did+'/administrative-state',raw_response=True)
 etag=headers.get('ETag') or headers.get('Etag')
 request=disable_request(d,raw,did,etag);h=key();h['If-Match']=etag
 status,headers,body=native('PUT','/api/v2/devices/'+did+'/administrative-state',request,expect=202,headers=h,raw_response=True)
 op=envelope(body)['id'];assert headers.get('Location')=='/api/v2/metadata-operations/'+ident(op)
 wait('normal disable receipt',lambda:get('/api/v2/metadata-operations/'+op).get('state')=='succeeded',120)
 assert get('/api/v2/devices/'+did)['administrativeState']=='disabled'
 time.sleep(15);assert_quiet(20)
 # Refresh scope through stock watcher outside this script, then check no new polls.
 print('PASS GATE normal owner disable receipt and quiet fixture')
elif phase=='quiet':
 st=load();assert get('/api/v2/devices/'+st['device'])['administrativeState']=='disabled'
 assert_quiet(20)
 print('PASS GATE no renewed mixed FC03 FC04 polls after normal scope refresh')
else:raise SystemExit('unknown test phase')
