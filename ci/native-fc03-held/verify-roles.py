"""Check real TCP authentication and precise least privilege before publication."""
import pathlib,subprocess,os
from preflight import runtime_guard
runtime_guard()
d=pathlib.Path(os.environ['TP819_LAB_PRIVATE_DIR']);project=os.environ['TP819_PROJECT']
image='registry.cn-hangzhou.aliyuncs.com/thingspanel/timescaledb@sha256:6066d80f3dd1c74d871220d0610f1f76cd682450728586592a61986e4476f570'
def psql(role,db,q,credential,ok=True):
 args=['docker','run','--rm','--network',project+'_thingspanel_network','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--mount','type=bind,src='+str(d/'private-role'/credential)+',dst=/run/pgpass,readonly','-e','PGPASSFILE=/run/pgpass','--entrypoint','psql',image,'-X','-At','-v','ON_ERROR_STOP=1','-h','postgres','-U',role,'-d',db,'-c',q]
 r=subprocess.run(args,capture_output=True,timeout=30)
 if ok:
  assert r.returncode==0, 'private role query failed';return r.stdout.decode().strip()
 assert r.returncode!=0,'negative query unexpectedly succeeded'
r='tp819_native_runtime';p='tp819_native_pub_modbus_tcp'
assert psql(r,'ThingsPanel','SELECT current_user,current_database()','runtime.pgpass')==r+'|ThingsPanel'
assert psql(p,'connector_runtime','SELECT current_user,current_database()','publisher.pgpass')==p+'|connector_runtime'
assert psql(r,'ThingsPanel',"""SELECT has_table_privilege(current_user,'plugin_runtime_identities','SELECT') AND has_table_privilege(current_user,'plugin_installations','SELECT') AND has_table_privilege(current_user,'devices','SELECT') AND has_table_privilege(current_user,'devices','INSERT') AND has_table_privilege(current_user,'devices','UPDATE') AND has_table_privilege(current_user,'device_configs','INSERT') AND has_table_privilege(current_user,'device_id_reservations','SELECT') AND has_table_privilege(current_user,'device_id_reservations','INSERT') AND has_column_privilege(current_user,'device_id_reservations','created_at','UPDATE') AND has_column_privilege(current_user,'native_runtime_managed_configurations','device_config_id','SELECT') AND NOT has_table_privilege(current_user,'users','SELECT') AND NOT has_table_privilege(current_user,'plugin_runtime_identities','INSERT,UPDATE,DELETE') AND NOT has_table_privilege(current_user,'plugin_installations','INSERT,UPDATE,DELETE') AND NOT has_table_privilege(current_user,'devices','DELETE') AND NOT has_schema_privilege(current_user,'public','CREATE') AND NOT has_database_privilege(current_user,'connector_runtime','CONNECT')""",'runtime.pgpass')=='t'
assert psql(p,'connector_runtime',"""SELECT has_table_privilege(current_user,'provider_releases','SELECT') AND has_table_privilege(current_user,'provider_releases','INSERT') AND has_table_privilege(current_user,'provider_publication_events','INSERT') AND NOT has_table_privilege(current_user,'provider_releases','UPDATE,DELETE') AND NOT has_table_privilege(current_user,'provider_publication_events','SELECT,UPDATE,DELETE') AND NOT has_schema_privilege(current_user,'public','CREATE') AND NOT has_database_privilege(current_user,'ThingsPanel','CONNECT')""",'publisher.pgpass')=='t'
assert psql(r,'ThingsPanel','SELECT count(*) FROM plugin_runtime_identities','runtime.pgpass')=='0'
assert psql(p,'connector_runtime','SELECT count(*) FROM provider_releases','publisher.pgpass')=='0'
psql(r,'ThingsPanel','SELECT count(*) FROM users','runtime.pgpass',False)
psql(r,'connector_runtime','SELECT 1','runtime.pgpass',False)
psql(p,'ThingsPanel','SELECT 1','publisher.pgpass',False)
print('PASS GATE dedicated runtime and publisher role TCP scope and negative access')
