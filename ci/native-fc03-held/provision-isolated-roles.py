"""Explicit fresh-lab grants from official Modbus README and exact source/trigger requirements."""
import importlib.util,pathlib,secrets,sys,os
from preflight import runtime_guard
runtime_guard()
d=pathlib.Path(sys.argv[1]);assert d==pathlib.Path(os.environ["TP819_LAB_PRIVATE_DIR"]); spec=importlib.util.spec_from_file_location('official_prepare',pathlib.Path('config/native/prepare.py')); m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
assert m.ROOT==pathlib.Path(os.environ['TP819_LAB_DIR']).resolve()
assert m.sql('ThingsPanel','SELECT count(*) FROM devices')=='0'
assert m.sql('ThingsPanel','SELECT count(*) FROM device_id_reservations')=='0'
assert m.sql('connector_runtime','SELECT count(*) FROM provider_releases')=='0'
assert m.sql('postgres',"SELECT count(*) FROM pg_roles WHERE rolcanlogin AND rolname NOT IN ('postgres','tp_native_readings','tp_native_simulator')")=='0'
assert m.sql('ThingsPanel',"SELECT count(*) FROM pg_trigger WHERE tgname='devices_identity_fence' AND NOT tgisinternal AND tgenabled='O'")=='1'
private=d/'private-role'; private.mkdir(mode=0o700)
r='tp819_native_runtime'; p='tp819_native_pub_modbus_tcp'; rp=secrets.token_hex(32); pp=secrets.token_hex(32)
def privatefile(name,raw):
 f=private/name
 fd=os.open(f,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as stream:stream.write(raw)
privatefile('runtime.dsn',f'postgresql://{r}:{rp}@postgres:5432/ThingsPanel?sslmode=disable')
privatefile('publisher.dsn',f'postgresql://{p}:{pp}@postgres:5432/connector_runtime?sslmode=disable')
privatefile('runtime.pgpass',f'postgres:5432:*:{r}:{rp}\n')
privatefile('publisher.pgpass',f'postgres:5432:*:{p}:{pp}\n')
# This fresh internal lab has no other login roles except stock postgres/readers.
# PG14 PUBLIC defaults CONNECT + TEMP and schema public CREATE; remove them
# in this disposable cluster only so two narrow logins cannot inherit other DBs/DDL.
dbs=m.sql('postgres',"SELECT datname FROM pg_database WHERE datallowconn ORDER BY datname").splitlines()
assert dbs==['ThingsPanel','automation','connector_runtime','device_metadata','notification','postgres','template1']
statements=['BEGIN',f"CREATE ROLE {r} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD '{rp}'",f"CREATE ROLE {p} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD '{pp}'"]
for db in dbs:
 statements.append(f'REVOKE CONNECT,TEMPORARY ON DATABASE "{db}" FROM PUBLIC')
statements.extend([f'GRANT CONNECT ON DATABASE "ThingsPanel" TO {r}',f'GRANT CONNECT ON DATABASE connector_runtime TO {p}','COMMIT'])
m.sql('postgres',';\n'.join(statements)+';')
# README runtime needs credential/installation reads, creation of projection
# configs/reservations, and projected device read/update. No DELETE/DDL/users.
# Exact shipped migration31 trigger SELECT FOR SHARE requires UPDATE on at
# least one reservation column; constrain it to created_at (no UPDATE executed).
m.sql('ThingsPanel',f"""BEGIN;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO {r};
GRANT SELECT ON plugin_runtime_identities,plugin_installations TO {r};
GRANT SELECT,INSERT,UPDATE ON devices TO {r};
GRANT INSERT ON device_configs TO {r};
GRANT SELECT(id) ON device_configs TO {r};
GRANT SELECT,INSERT ON device_id_reservations TO {r};
GRANT UPDATE(created_at) ON device_id_reservations TO {r};
GRANT SELECT(device_config_id) ON native_runtime_managed_configurations TO {r};
COMMIT;""")
m.sql('connector_runtime',f"""BEGIN;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO {p};
GRANT SELECT,INSERT ON provider_releases TO {p};
GRANT INSERT ON provider_publication_events TO {p};
COMMIT;""")
print('PASS official documented dedicated runtime and protocol publisher role grants in fresh private lab; no credential printed')
