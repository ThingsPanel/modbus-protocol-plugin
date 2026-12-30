"""Native-only opt-in wiring and post-startup migration readback for fresh CI lab."""
import hashlib,importlib.util,pathlib,sys,subprocess,os,json,yaml
from preflight import runtime_guard,normalized
runtime_guard()
phase=sys.argv[1];d=pathlib.Path(os.environ['TP819_LAB_PRIVATE_DIR']);root=pathlib.Path(os.environ['TP819_LAB_DIR'])
spec=importlib.util.spec_from_file_location('official_prepare',root/'config/native/prepare.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
if phase=='verify-startup':
 # The official stock prefix has already started and health-checked backend.
 # Its component migration owner, not installer_migrations, applies 26/27/31.
 import migration_readback as gate
 ce=pathlib.Path(os.environ['TP819_CE_SOURCE'])
 try:
  gate.verify_post_startup(m.sql,
   lambda n:subprocess.check_output(['docker','run','--rm','--pull','never','--network','none','--read-only','--entrypoint','/bin/cat','registry.cn-hangzhou.aliyuncs.com/thingspanel/thingspanel-go@sha256:eb1409e8804845420f634a74c314ffc6debd580e52c19d4e6ce8cb8d8e7b0281',f'/go/src/app/sql/{n}.sql'],stderr=subprocess.DEVNULL),
   lambda n:(ce/'sql'/f'{n}.sql').read_bytes())
 except gate.MigrationGateError as e:
  print('FAIL NATIVE MIGRATION GATE '+e.label,flush=True)
  raise SystemExit(1) from None
 print('PASS GATE actual official backend startup component migrations exact 26 27 31 and empty lab; no replay')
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
