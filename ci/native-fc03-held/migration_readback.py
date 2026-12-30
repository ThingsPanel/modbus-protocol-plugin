"""Post-startup verification only. Never repair or replay a migration.
Exact official backend component ledger is authoritative after healthy startup."""
import hashlib

ROWS=(
 (26,'native-binding','88e569c1a60f5a912f94443988747c623e17a0db923cbcc0f38d75ab1989dc9c'),
 (27,'native-binding','d1b4171c0e097141752743b7f4b04802f443021b6b25cb98103f6358ba279275'),
 (31,'device-identity','115b8c9c719acd35210e97fd8d4018488d2eb28a78f769e4734c28d9b2e17913'),
)
CHECKS=(
 ('empty-devices','ThingsPanel','SELECT count(*) FROM devices','0'),
 ('empty-provider-catalog','connector_runtime','SELECT count(*) FROM provider_releases','0'),
 ('no-duplicate-installer-ledger','ThingsPanel',"SELECT count(*) FROM installer_migrations WHERE component='community-ext' AND version IN (26,27,31)",'0'),
 ('metadata42-ledger','device_metadata',"SELECT checksum FROM installer_migrations WHERE component='device_metadata' AND version=42",'983e21c3f8389702b705d22a52b7828a1cc9116a3d1ed2e72eab74a8aa162bc4'),
 ('component-ledger-present','ThingsPanel',"SELECT to_regclass('public.native_component_migration_ledger') IS NOT NULL",'t'),
 ('native-binding-ledger-size','ThingsPanel',"SELECT count(*) FROM public.native_component_migration_ledger WHERE module_name='native-binding'",'2'),
 ('identity-ledger-size','ThingsPanel',"SELECT count(*) FROM public.native_component_migration_ledger WHERE module_name='device-identity'",'1'),
)
SCHEMA_CHECKS=(
 ('native-model-columns','ThingsPanel',"""SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name='device_configs' AND (
 (column_name IN ('native_thing_model_id','native_thing_model_snapshot_id') AND data_type='character varying' AND character_maximum_length=36 AND is_nullable='YES') OR
 (column_name='native_thing_model_revision' AND data_type='integer' AND is_nullable='YES') OR
 (column_name='native_binding_revision' AND data_type='integer' AND is_nullable='NO' AND column_default IN ('0','(0)')))""",'4'),
 ('native-model-constraints','ThingsPanel',"""SELECT count(*) FROM pg_constraint WHERE conrelid='public.device_configs'::regclass AND contype='c' AND convalidated AND conname IN ('device_configs_native_binding_fields_check','device_configs_native_binding_revision_check','device_configs_native_legacy_binding_exclusive_check')""",'3'),
 ('market-binding-table','ThingsPanel',"SELECT to_regclass('public.market_native_model_imports') IS NOT NULL",'t'),
 ('reservation-columns','ThingsPanel',"""SELECT count(*) FROM information_schema.columns WHERE table_schema='public' AND table_name='device_id_reservations' AND (
 (column_name IN ('id','tenant_id') AND data_type='text' AND is_nullable='NO') OR
 (column_name='state' AND data_type='character varying' AND character_maximum_length=16 AND is_nullable='NO') OR
 (column_name='created_at' AND data_type='timestamp with time zone' AND is_nullable='NO') OR
 (column_name='deleted_at' AND data_type='timestamp with time zone' AND is_nullable='YES'))""",'5'),
 ('reservation-constraints','ThingsPanel',"""SELECT count(*) FROM pg_constraint WHERE conrelid='public.device_id_reservations'::regclass AND convalidated AND ((contype='p' AND conname='device_id_reservations_pkey') OR (contype='c' AND conname IN ('device_id_reservations_state_check','device_id_reservations_lifecycle_check')))""",'3'),
 ('identity-fence','ThingsPanel',"""SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_proc p ON p.oid=t.tgfoid JOIN pg_namespace pn ON pn.oid=p.pronamespace
 WHERE n.nspname='public' AND c.relname='devices' AND t.tgname='devices_identity_fence' AND NOT t.tgisinternal AND t.tgenabled='O' AND t.tgtype=31 AND pn.nspname='public' AND p.proname='enforce_device_identity_fence' AND NOT p.prosecdef AND array_to_string(p.proconfig,';')='search_path=public, pg_temp' AND pg_get_triggerdef(t.oid)='CREATE TRIGGER devices_identity_fence BEFORE INSERT OR DELETE OR UPDATE OF id, tenant_id ON public.devices FOR EACH ROW EXECUTE FUNCTION enforce_device_identity_fence()'""",'1'),
 ('empty-reservations','ThingsPanel','SELECT count(*) FROM device_id_reservations','0'),
)
class MigrationGateError(Exception):
 def __init__(self,label):
  self.label=label
  super().__init__(label)

def expect(sql,label,db,q,expected):
 try: actual=sql(db,q)
 except Exception:raise MigrationGateError(label) from None
 if actual!=expected:raise MigrationGateError(label)

def verify_post_startup(sql,load_image,load_source):
 for label,db,q,expected in CHECKS:expect(sql,label,db,q,expected)
 for n,module,h in ROWS:
  label=f'shipped-{n}-source'
  try:
   raw=load_image(n);source=load_source(n)
   if raw!=source or hashlib.sha256(raw).hexdigest()!=h:raise ValueError()
  except Exception:raise MigrationGateError(label) from None
  # Official MigrationChecksum normalizes CRLF; exact pinned official bytes
  # here are LF and the official component receipt must be exactly their SHA.
  expect(sql,f'component-ledger-{n}','ThingsPanel',f"SELECT count(*) FROM public.native_component_migration_ledger WHERE module_name='{module}' AND file_name='{n}.sql' AND checksum='{h}'",'1')
 for label,db,q,expected in SCHEMA_CHECKS:expect(sql,label,db,q,expected)
 # Recheck emptiness after verification; no data mutation is performed.
 expect(sql,'empty-devices','ThingsPanel','SELECT count(*) FROM devices','0')
 expect(sql,'empty-provider-catalog','connector_runtime','SELECT count(*) FROM provider_releases','0')
