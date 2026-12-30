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
