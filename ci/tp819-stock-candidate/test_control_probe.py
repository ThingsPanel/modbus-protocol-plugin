"""Offline unit contracts; never connect to actual network or stock API."""
import socket,struct,unittest,types
from unittest.mock import Mock,patch
import control_probe as p

def decode(case,pdu,tx=9):
    one,two=socket.socketpair()
    try:
        one.sendall(p.wrap(case.proto,tx,pdu))
        return p.parse_frame(two,case.proto)
    finally:one.close();two.close()

def write_pdu(case):
    if case.write_fc==5:return struct.pack('>BBHH',p.UNIT,5,p.ADDR,0xff00)
    if case.write_fc==6:return struct.pack('>BBHH',p.UNIT,6,p.ADDR,int(case.requested))
    return struct.pack('>BBHHB',p.UNIT,16,p.ADDR,2,4)+struct.pack('>i',int(case.requested))

class TestFixture(unittest.TestCase):
    def test_case_names_unique_and_both_transports(self):
        self.assertEqual(len(p.CASES),len({(c.proto,c.name) for c in p.CASES}))
        for proto in ('RTU','TCP'):
            self.assertEqual({c.write_fc for c in p.CASES if c.proto==proto and c.mode=='applied'},{5,6,16})
    def test_read_all_cases_and_actual_positive_mutations(self):
        for c in p.CASES:
            f=p.Fixture('172.31.219.240','fixture',c)
            req=struct.pack('>BBHH',1,c.read_fc,p.ADDR,c.qty)
            tx,fc,addr,word,body=decode(c,req)
            reply=f.reply(tx,fc,addr,word,body)
            self.assertEqual(reply,p.read_reply(c,tx,c.initial))
            self.assertEqual(f.snapshot(),(1,0,c.initial,[]))
            if c.mode=='applied':
                req=write_pdu(c);tx,fc,addr,word,body=decode(c,req)
                ack=f.reply(tx,fc,addr,word,body)
                self.assertEqual(ack,p.wrap(c.proto,tx,req[:6]))
                self.assertEqual(f.snapshot(),(1,1,c.requested,[c.requested]))
                self.assertEqual(f.reply(*decode(c,struct.pack('>BBHH',1,c.read_fc,p.ADDR,c.qty))),p.read_reply(c,tx,c.requested))
    def test_ack_only_and_bad_ack_never_mutate(self):
        for c in p.CASES:
            if c.mode in ('applied','no-wire'):continue
            f=p.Fixture('172.31.219.240','fixture',c);req=write_pdu(c)
            tx,fc,addr,word,body=decode(c,req);reply=f.reply(tx,fc,addr,word,body)
            self.assertEqual(f.snapshot(),(0,1,c.initial,[c.requested]))
            if c.mode=='ack-only':self.assertEqual(reply,p.wrap(c.proto,tx,req[:6]))
            else:self.assertNotEqual(reply,p.wrap(c.proto,tx,req[:6]))
    def test_wrong_crc_tx_echo_exact(self):
        cases={c.mode:c for c in p.CASES if not c.rejected}
        c=cases['wrong-crc'];q=write_pdu(c);a=p.ack_reply(c,None,q)
        self.assertEqual(a[:-2],q[:6]);self.assertNotEqual(a[-2:],p.crc16(a[:-2]))
        c=cases['wrong-tx'];q=write_pdu(c);a=p.ack_reply(c,9,q);self.assertEqual(struct.unpack('>H',a[:2])[0],10);self.assertEqual(a[6:],q[:6])
        c=cases['wrong-echo'];q=write_pdu(c);a=p.ack_reply(c,9,q);self.assertNotEqual(a[6:],q[:6])
        c=cases['exception'];q=write_pdu(c);a=p.ack_reply(c,None,q);self.assertEqual(a[1],q[1]|0x80)
        c=cases['empty'];self.assertEqual(p.ack_reply(c,9,write_pdu(c)),b'')
    def test_no_wire_case_unexpected_request_counted_never_applied(self):
        c=next(x for x in p.CASES if x.rejected and x.read_fc==4)
        f=p.Fixture('172.31.219.240','fixture',c);q=struct.pack('>BBHH',1,6,p.ADDR,43)
        with self.assertRaises(AssertionError):f.reply(*decode(c,q))
        self.assertEqual(f.snapshot(),(0,1,c.initial,[]))
    def test_duplicate_mutation_refused(self):
        c=next(x for x in p.CASES if x.mode=='applied' and x.read_fc==3)
        f=p.Fixture('172.31.219.240','fixture',c);req=decode(c,write_pdu(c));f.reply(*req)
        with self.assertRaises(AssertionError):f.reply(*req)
        self.assertEqual(f.snapshot()[1],2)
    def test_invalid_wire_framing_rejected(self):
        c=p.CASES[0];one,two=socket.socketpair()
        try:
            q=p.wrap('RTU',None,struct.pack('>BBHH',1,1,p.ADDR,1));one.sendall(q[:-1]+bytes([q[-1]^1]))
            with self.assertRaises(AssertionError):p.parse_frame(two,'RTU')
        finally:one.close();two.close()
    def test_explicit_lab_network_only(self):
        for host in ('127.0.0.1','192.0.2.1','10.0.0.1','example.invalid'):
            with self.assertRaises((ValueError,AssertionError)):p.Fixture(host,'fixture',p.CASES[0])
    def test_submit_exact_one_shot_and_no_false_permission_error(self):
        c=next(x for x in p.CASES if x.rejected)
        base=types.SimpleNamespace(api=Mock(return_value=None))
        self.assertEqual(p.submit_once(base,'fake-tenant','fake-child',c),'api-admitted')
        base.api.assert_called_once_with('POST','/api/v1/telemetry/datas/pub','fake-tenant',{'device_id':'fake-child','value':'{"generic_probe":1}'})
        for msg in ('POST /api/v1/telemetry/datas/pub: HTTP 400, code 400','POST /api/v1/telemetry/datas/pub: returned code 403'):
            base.api=Mock(side_effect=RuntimeError(msg));self.assertEqual(p.submit_once(base,'t','d',c),'api-rejected-4xx');self.assertEqual(base.api.call_count,1)
        for msg in ('POST /api/v1/telemetry/datas/pub: HTTP 500, code 400','timeout','POST /api/v1/telemetry/datas/pub: returned code 400000'):
            base.api=Mock(side_effect=RuntimeError(msg))
            with self.assertRaises(RuntimeError):p.submit_once(base,'t','d',c)
            self.assertEqual(base.api.call_count,1)
        base.api=Mock(side_effect=RuntimeError('POST /api/v1/telemetry/datas/pub: HTTP 400, code 400'))
        with self.assertRaises(RuntimeError):p.submit_once(base,'t','d',p.CASES[0])
    def test_fresh_measured_timestamp_required(self):
        b=types.SimpleNamespace(telemetry=Mock(),eq=lambda a,c:a==c)
        before={'ts':10,'value':17}
        for x,ok in (({'ts':10,'value':17},False),({'ts':11,'value':17},True),({'ts':11,'value':43},False),({'value':17},False)):
            b.telemetry.return_value=x
            self.assertEqual(p.fresh_baseline(b,'tenant','id',before,17),ok)
    def test_all_history_values_checked(self):
        b=types.SimpleNamespace(history=Mock(return_value=[{'value':17},{'value':43}]),telemetry=Mock(return_value={'ts':11,'value':17}),eq=lambda a,c:a==c)
        with self.assertRaises(AssertionError):p.values_only(b,'tenant','id',0,[17])
        self.assertEqual(len(p.values_only(b,'tenant','id',0,[17,43])[0]),2)
    def test_runner_guard(self):
        with patch.dict(p.os.environ,{},clear=True):
            with self.assertRaises(AssertionError):p.run_control_cases(None,None,None)
if __name__=='__main__':unittest.main(verbosity=2)
