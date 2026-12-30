"""Offline test of pure fixture + private contract, no Docker or API runner."""
import json, pathlib, socket, struct, threading, unittest, uuid
from fixture import Fixture
from owner_contract import *
from preflight import EXPECTED,normalized
class Contract(unittest.TestCase):
 def test_fc03_loopback_two_values_and_bad_unit(self):
  with Fixture() as f:
   t=threading.Thread(target=f.serve_forever,daemon=True);t.start()
   def read(v,tx,unit=7):
    with socket.create_connection(f.server_address,timeout=2) as s:
     s.sendall(struct.pack('>HHHBBHH',tx,0,6,unit,3,10,1))
     if unit!=7:self.assertEqual(s.recv(100),b'');return
     self.assertEqual(s.recv(100),struct.pack('>HHHBBBH',tx,0,5,7,3,2,v))
   read(123,1);f.set_offline_value(456);read(456,2);read(456,3,8)
   self.assertEqual(f.data['read_count'],2);self.assertEqual(f.data['reject_count'],1)
   f.shutdown();t.join()
 def test_fc04_exact_wire_negative_functions_and_range(self):
  with Fixture(function=4) as f:
   t=threading.Thread(target=f.serve_forever,daemon=True);t.start()
   def request(fc,unit=7,addr=10,qty=1,v=None):
    with socket.create_connection(f.server_address,timeout=2) as s:
     s.sendall(struct.pack('>HHHBBHH',5,0,6,unit,fc,addr,qty))
     self.assertEqual(s.recv(100),b'' if v is None else struct.pack('>HHHBBBH',5,0,5,7,4,2,v))
   request(4,v=123);f.set_offline_value(456);request(4,v=456)
   for fc in (1,2,3,5,6,15,16,23):request(fc)
   request(4,unit=8);request(4,addr=11);request(4,qty=0);request(4,qty=2)
   self.assertEqual(f.data['read_count'],2);self.assertEqual(f.data['reject_count'],12)
   f.shutdown();t.join()
 def test_mixed_exact_concurrent_wire_and_independent_counts(self):
  from concurrent.futures import ThreadPoolExecutor
  with Fixture(function=None) as f:
   t=threading.Thread(target=f.serve_forever,daemon=True);t.start()
   def request(fc,unit=7,addr=10,qty=1):
    with socket.create_connection(f.server_address,timeout=2) as sock:
     sock.sendall(struct.pack('>HHHBBHH',fc,0,6,unit,fc,addr,qty))
     return sock.recv(100)
   with ThreadPoolExecutor(2) as pool:
    for values in ((123,789),(456,1011)):
     f.set_offline_mixed({'3':values[0],'4':values[1]})
     result=list(pool.map(request,(3,4)))
     self.assertEqual(result,[struct.pack('>HHHBBBH',fc,0,5,7,fc,2,val) for fc,val in zip((3,4),values)])
   for fc in (1,2,5,6,15,16,23):self.assertEqual(request(fc),b'')
   for fc in (3,4):
    self.assertEqual(request(fc,unit=8),b'');self.assertEqual(request(fc,addr=11),b'');self.assertEqual(request(fc,qty=2),b'')
   self.assertEqual(f.data['counts'],{'3':2,'4':2});self.assertEqual(f.data['read_count'],4);self.assertEqual(f.data['reject_count'],13)
   f.shutdown();t.join()
 def test_mixed_owner_independent_current_history_and_contract(self):
  h='a'*64;v={'providerId':EXPECTED['provider_id'],'protocols':['MODBUS_TCP'],'deviceKinds':['standalone'],'version':'0.0.2+'+h,'schemaDigest':'b'*64}
  published={'modelID':str(uuid.uuid4()),'publishedRevision':1,'checksum':'fixture'}
  model=mixed_model_request('tp819-mixed-test')
  self.assertEqual([f['identifier'] for f in model['model']['fields']],['holding_value','input_value'])
  cfg=mixed_template_request('tp819-mixed-test',published,v,h,'0.0.2')['configuration']['access']['parameters']['CommandRawList']
  self.assertEqual([(r['FunctionCode'],r['StartingAddress'],r['Quantity'],r['DataIdentifierListStr']) for r in cfg],[(3,10,1,'holding_value'),(4,10,1,'input_value')])
  did=str(uuid.uuid4());first='2026-12-30T00:00:00Z';second='2026-12-30T00:00:05Z'
  def row(i,v,ts):return {'deviceId':did,'identifier':i,'kind':'telemetry','value':v,'observedAt':ts}
  a,b=row('holding_value',123,first),row('input_value',789,first)
  self.assertEqual(set(mixed_current({'items':[a,b],'total':2},did,{'holding_value':123,'input_value':789})),{'holding_value','input_value'})
  for invalid in ([a,a],[a,dict(b,value=123)],[a,dict(b,deviceId='foreign')]):
   with self.assertRaises(ValueError):mixed_current({'items':invalid,'total':2},did,{'holding_value':123,'input_value':789})
  for ident,i,j in (('holding_value',123,456),('input_value',789,1011)):
   r1,r2=row(ident,i,first),row(ident,j,second)
   self.assertEqual(set(mixed_history({'data':{'items':[r1,r2]}},did,{i,j},ident)),{i,j})
   for bad in ([r1,dict(r2,value=0)],[r1,dict(r2,identifier='other')],[r1,dict(r2,observedAt=first)]):
    with self.assertRaises(ValueError):mixed_history({'data':{'items':bad}},did,{i,j},ident)
 def test_private_provider_and_exact_target(self):
  h='a'*64;v={'providerId':EXPECTED['provider_id'],'protocols':['MODBUS_TCP'],'deviceKinds':['standalone'],'version':'0.0.1+'+h,'schemaDigest':'b'*64}
  published={'modelID':str(uuid.uuid4()),'publishedRevision':1,'checksum':'fixture'}
  t=template_request('tp819-fc03-test',published,v,h,'0.0.1')
  self.assertNotIn('administrativeState',t)
  self.assertEqual(t['configuration']['access']['parameters']['CommandRawList'][0]['FunctionCode'],3)
  t4=template_request('tp819-fc04-test',published,v,h,'0.0.1',function=4)
  self.assertEqual(t4['configuration']['access']['parameters']['CommandRawList'][0]['FunctionCode'],4)
  with self.assertRaises(ValueError):template_request('tp819-fc04-test',published,v,h,'0.0.1',function=6)
  owner='abc12345';o={'tenantId':normalized(owner),'administrativeState':'enabled','id':str(uuid.uuid4())}
  d=device_request('tp819-fc03-test',o,owner);self.assertEqual(d['deviceParameters'],{'host':'172.31.219.80','port':15020,'unitId':7})
  with self.assertRaises(ValueError):device_request('tp819-fc03-test',o,'def12345')
  with self.assertRaises(ValueError):provider_pin(v,'c'*64,'0.0.1')
if __name__=='__main__':unittest.main()
