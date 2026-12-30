"""Offline logic/sanitization test using exact pinned official migration source bytes.
No database, Docker, or real owner state."""
import hashlib,os,pathlib,subprocess,unittest
from migration_readback import CHECKS,ROWS,SCHEMA_CHECKS,verify_post_startup,MigrationGateError
class ReadbackTest(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  root=os.environ.get('TP819_TEST_CE_SOURCE')
  if not root:raise unittest.SkipTest('provide local exact public CE source repository')
  cls.sql={}
  for n,_,h in ROWS:
   raw=subprocess.check_output(['git','-C',root,'show',f'333504939eac3723af937ed5e5171f3ecc3a0dc1:sql/{n}.sql'])
   assert hashlib.sha256(raw).hexdigest()==h
   cls.sql[n]=raw
 def setUp(self):
  self.all={}
  for label,db,q,want in (*CHECKS,*SCHEMA_CHECKS):self.all[(db,q)]=want
  for n,module,h in ROWS:
   self.all[('ThingsPanel',f"SELECT count(*) FROM public.native_component_migration_ledger WHERE module_name='{module}' AND file_name='{n}.sql' AND checksum='{h}'")]='1'
  self.calls=[]
 def read(self,db,q):
  assert q.lstrip().startswith('SELECT '), 'read-only queries only'
  self.calls.append((db,q))
  return self.all[(db,q)]
 def source(self,n):return self.sql[n]
 def verify(self):return verify_post_startup(self.read,self.source,self.source)
 def deny(self,label):
  with self.assertRaises(MigrationGateError) as e:self.verify()
  self.assertEqual(e.exception.label,label)
 def test_official_startup_receipts_accepted_read_only(self):
  self.verify();self.assertEqual(len(self.calls),len(CHECKS)+len(ROWS)+len(SCHEMA_CHECKS)+2)
 def test_missing_post_start_ledger_failed_closed(self):
  for label,db,q,_ in CHECKS:
   if label=='component-ledger-present':self.all[(db,q)]='f'
  self.deny('component-ledger-present')
 def test_duplicate_installer_migration_refused(self):
  for label,db,q,_ in CHECKS:
   if label=='no-duplicate-installer-ledger':self.all[(db,q)]='1'
  self.deny('no-duplicate-installer-ledger')
 def test_incomplete_binding_checksum_refused(self):
  n,module,h=ROWS[1]
  self.all[('ThingsPanel',f"SELECT count(*) FROM public.native_component_migration_ledger WHERE module_name='{module}' AND file_name='{n}.sql' AND checksum='{h}'")]='0'
  self.deny('component-ledger-27')
 def test_changed_image_bytes_refused(self):
  with self.assertRaises(MigrationGateError) as e:
   verify_post_startup(self.read,lambda n:self.sql[n]+b'x' if n==31 else self.sql[n],self.source)
  self.assertEqual(e.exception.label,'shipped-31-source')
 def test_identity_fence_or_config_schema_refused(self):
  for label,db,q,_ in SCHEMA_CHECKS:
   if label=='identity-fence':self.all[(db,q)]='0'
  self.deny('identity-fence')
 def test_private_query_error_only_fixed_label(self):
  def bad(db,q):raise RuntimeError('secret-looking diagnostic must not leave private logs')
  with self.assertRaises(MigrationGateError) as e:verify_post_startup(bad,self.source,self.source)
  self.assertEqual(str(e.exception),'empty-devices')
  self.assertIsNone(e.exception.__cause__)
if __name__=='__main__':unittest.main()
