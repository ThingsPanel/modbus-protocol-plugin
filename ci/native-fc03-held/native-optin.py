"""Explicit native-only opt-in for fresh CI lab, exact stock-shipped official migrations only."""
import hashlib,importlib.util,pathlib,sys,subprocess,os,json,yaml
from preflight import runtime_guard,normalized
runtime_guard()
phase=sys.argv[1];d=pathlib.Path(os.environ['TP819_LAB_PRIVATE_DIR']);root=pathlib.Path(os.environ['TP819_LAB_DIR'])
spec=importlib.util.spec_from_file_location('official_prepare',root/'config/native/prepare.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
if phase=='migrate':
 assert m.sql('ThingsPanel','SELECT count(*) FROM devices')=='0'
 assert m.sql('connector_runtime','SELECT count(*) FROM provider_releases')=='0'
 assert m.sql('ThingsPanel',"SELECT count(*) FROM installer_migrations WHERE component='community-ext' AND version IN (26,31)")=='0'
 assert m.sql('ThingsPanel',"SELECT to_regclass('public.device_id_reservations') IS NULL")=='t'
 assert m.sql('device_metadata',"SELECT checksum FROM installer_migrations WHERE component='device_metadata' AND version=42")=='983e21c3f8389702b705d22a52b7828a1cc9116a3d1ed2e72eab74a8aa162bc4'
 target=d/'migrations';target.mkdir(mode=0o700)
 ce=pathlib.Path(os.environ['TP819_CE_SOURCE'])
 for n,h in [(26,'88e569c1a60f5a912f94443988747c623e17a0db923cbcc0f38d75ab1989dc9c'),(31,'115b8c9c719acd35210e97fd8d4018488d2eb28a78f769e4734c28d9b2e17913')]:
  p=target/f'{n}.sql'
  raw=subprocess.check_output(['docker','run','--rm','--network','none','--read-only','--entrypoint','/bin/cat','registry.cn-hangzhou.aliyuncs.com/thingspanel/thingspanel-go@sha256:eb1409e8804845420f634a74c314ffc6debd580e52c19d4e6ce8cb8d8e7b0281',f'/go/src/app/sql/{n}.sql'])
  assert raw==(ce/'sql'/f'{n}.sql').read_bytes() and hashlib.sha256(raw).hexdigest()==h
  p.write_bytes(raw);m.apply_migrations('ThingsPanel','community-ext',[p])
  assert m.sql('ThingsPanel',f"SELECT checksum FROM installer_migrations WHERE component='community-ext' AND version={n}")==h
 assert m.sql('ThingsPanel',"SELECT count(*) FROM information_schema.columns WHERE table_name='device_configs' AND column_name IN ('native_thing_model_id','native_thing_model_snapshot_id','native_thing_model_revision','native_binding_revision')")=='4'
 assert m.sql('ThingsPanel',"SELECT count(*) FROM pg_trigger WHERE tgname='devices_identity_fence' AND NOT tgisinternal AND tgenabled='O'")=='1'
 assert m.sql('ThingsPanel','SELECT count(*) FROM device_id_reservations')=='0'
 print('PASS GATE actual stock missing migrations26/31 opt-in applied exact official source checksums no rows')
elif phase=='wiring':
 owner=json.loads((d/'private-role/owners.private.json').read_text())['owner']
 assert normalized(owner['raw_tenant'])==owner['native_tenant']
 ds=(d/'private-role/runtime.dsn').read_text().strip()
 p=root/'.env';text=p.read_text()
 for k,v in {'TP819_LAB_RUNTIME_DSN':ds,'TP819_LAB_OWNER_RAW_TENANT':owner['raw_tenant'],'TP819_LAB_OWNER_NATIVE_TENANT':owner['native_tenant']}.items():
  assert k+'=' not in text;text+=k+'='+v+'\n'
 assert text.count('TP_MODBUS_DIRECT_ALLOWED_TARGETS=disabled\n')==1
 text=text.replace('TP_MODBUS_DIRECT_ALLOWED_TARGETS=disabled\n','TP_MODBUS_DIRECT_ALLOWED_TARGETS=172.31.219.80:15020\n')
 p.write_text(text);p.chmod(0o600)
 compose=root/'docker-compose.yml';x=yaml.safe_load(compose.read_text());env=x['services']['encore-api']['environment'];assert isinstance(env,dict)
 for k,v in {'TP_PLUGIN_RUNTIME_POSTGRES_DSN':'${TP819_LAB_RUNTIME_DSN:?private actual runtime DSN required}','TP_MODBUS_TCP_PROVIDER_IDS':'cbe20c74-ef5e-5245-81cd-409ad2832c91','TP_MODBUS_PLUGIN_TENANTS':'${TP819_LAB_OWNER_RAW_TENANT:?actual raw tenant required}','TP_MODBUS_DIRECT_ALLOWED_TENANTS':'${TP819_LAB_OWNER_NATIVE_TENANT:?actual normalized tenant required}','TP_MODBUS_DIRECT_ALLOWED_TARGETS':'172.31.219.80:15020'}.items():
  assert k not in env;env[k]=v
 compose.write_text(yaml.safe_dump(x,sort_keys=False))
 print('PASS GATE exact dedicated runtime role and owner native target wiring')
else:raise SystemExit('unknown opt-in phase')
