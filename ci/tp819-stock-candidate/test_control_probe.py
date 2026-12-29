"""Offline unit contracts; never connect to actual network or stock API."""
import contextlib,io,json,pathlib,re,socket,struct,subprocess,unittest,types,uuid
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
    def test_all_17_stock_device_number_and_payload_bounds(self):
        ids=set();self.assertEqual(len(p.CASES),17)
        for c in p.CASES:
            calls=[];reports=[]
            def create(path,tenant,name,body):
                calls.append((path,name,body))
                return str(uuid.uuid5(uuid.NAMESPACE_DNS,name))
            b=types.SimpleNamespace(create=create,api=Mock(),report=lambda a,z:reports.append((a,z)),os=types.SimpleNamespace(getcwd=lambda:'/fixture'))
            with patch.object(p.subprocess,'run') as sync:
                voucher,did,cleanup=p.make_binding(b,'fake-fixture-tenant',c)
                sync.assert_called_once()
            t='TP819-RAW-CONTROL-'+c.proto+'-'+c.name
            self.assertEqual([x[0] for x in calls],['/api/v1/device/template','/api/v1/device_config','/api/v1/device_config','/api/v1/device','/api/v1/device'])
            self.assertLessEqual(len(calls[0][1]),255)
            self.assertTrue(all(len(x[1])<=99 for x in calls[1:3]))
            self.assertEqual([x[1] for x in calls[3:]],[t+'-gateway',t+'-child'])
            for idx,role in ((3,'G'),(4,'C')):
                body=calls[idx][2];number=body['device_number']
                self.assertEqual(number,p.fixture_device_number(c,role))
                self.assertLessEqual(len(number),36);self.assertNotIn(number,ids);ids.add(number)
                self.assertEqual(body['name'],calls[idx][1]);self.assertLessEqual(len(body['name']),255)
                self.assertLessEqual(len(body['device_config_id']),36)
            self.assertLessEqual(len(calls[3][2]['voucher']),500)
            self.assertEqual(json.loads(calls[3][2]['voucher']),{'reg_pkg':voucher})
            self.assertLessEqual(len(calls[4][2]['parent_id']),36)
            self.assertLessEqual(len(calls[4][2]['sub_device_addr']),36)
            self.assertEqual(calls[4][2]['sub_device_addr'],str(p.UNIT))
            self.assertEqual(json.loads(calls[2][2]['protocol_config'])['CommandRawList'][0]['FunctionCode'],c.read_fc)
            self.assertEqual(b.api.call_args_list[0].args[3]['read_write_flag'],'RW')
            self.assertEqual([x[1] for x in reports],['binding-'+s for s in p.BIND_STAGES]+['legacy-rw-binding'])
            self.assertEqual(cleanup[0][1],did)
        self.assertEqual(len(ids),34)
        first='TP819-RAW-CONTROL-RTU-valid-coil'
        self.assertEqual((len(first+'-gateway'),len(first+'-child')),(40,38))
    def test_binding_stage_sanitizes_error_only(self):
        b=types.SimpleNamespace(report=Mock())
        label='RTU-valid-coil'
        errors=[
            (RuntimeError('POST /api/v1/device: HTTP 400, code 1000'),'HTTP_400 CODE_1000'),
            (RuntimeError('POST /api/v1/device: returned code 123'),'HTTP_UNKNOWN CODE_123'),
            (RuntimeError('POST /api/v1/device: HTTP 500, code None'),'HTTP_500 CODE_NONE'),
            (RuntimeError('POST /api/v1/device: HTTP 400, code secret-payload'),'ERROR_UNCLASSIFIED'),
            (RuntimeError('private-token=SECRET'),'ERROR_UNCLASSIFIED'),
            (AssertionError('SECRET'),'ASSERTION_FAILED'),
            (subprocess.CalledProcessError(1,['SECRET']),'SUBPROCESS_FAILED'),
        ]
        for exc,expected in errors:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                with self.assertRaises(type(exc)):p.binding_step(b,label,'gateway-device',Mock(side_effect=exc))
            self.assertEqual(out.getvalue(),'FAIL_BINDING '+label+' gateway-device '+expected+'\n')
        b.report.assert_not_called()
        self.assertEqual(p.binding_step(b,label,'gateway-device',Mock(return_value='fixture-id')),'fixture-id')
        b.report.assert_called_once_with(label,'binding-gateway-device')
    def test_export_whitelist_does_not_leak_raw(self):
        text=pathlib.Path(__file__).with_name('prepare_harness.py').read_text()
        line=next(l for l in text.splitlines() if l.startswith("grep -E '^FAIL_BINDING"))
        pattern=line.split("'",2)[1]
        for value,ok in (
            ('FAIL_BINDING RTU-valid-coil gateway-device HTTP_400 CODE_1000',True),
            ('FAIL_BINDING TCP-no-wire-fraction child-device HTTP_UNKNOWN CODE_NONE',True),
            ('FAIL_BINDING RTU-valid-coil scope-refresh SUBPROCESS_FAILED',True),
            ('FAIL_BINDING RTU-valid-coil gateway-device HTTP_400 CODE_1000 SECRET',False),
            ('FAIL_BINDING RTU-valid-coil gateway-device private-token=SECRET',False),
            ('FAIL_BINDING RTU-valid-coil secret-step HTTP_400 CODE_1000',False)):
            self.assertEqual(bool(re.fullmatch(pattern,value)),ok)
    def test_full_run_case_mock_all_paths_after_binding(self):
        # Exercise the actual orchestration function, not just wire helpers.
        # All API, time progress, fixture socket and measurements are synthetic
        # mocks, strictly offline; this is not stock platform evidence.
        import threading
        for c in p.CASES:
            with self.subTest(case=c.proto+'-'+c.name):
                active=[];history=[];current={};clock=[100];fixtures=[]
                class FakeFixture:
                    def __init__(self,ip,voucher,case):
                        self.case=case;self.state=case.initial;self.reads=0;self.writes=0;self.write_values=[]
                        self.errors=[];self.ack_sent=threading.Event();self.closed_by_driver=threading.Event();self.started=False;self.closed=False
                        active[:]=[self];fixtures.append(self)
                    def start(self):
                        self.started=True
                    def close(self):
                        self.closed=True
                    def snapshot(self):
                        return self.reads,self.writes,self.state,list(self.write_values)
                    def poll(self):
                        assert self.started and not self.closed
                        self.reads+=1;clock[0]+=1
                        value=self.state*2 if self.case.equation else self.state
                        current.update(ts=clock[0],value=value);history.append(dict(current))
                def wait(label,stage,fn,timeout):
                    for _ in range(10):
                        f=active[0]
                        if not f.closed:f.poll()
                        if fn():return
                    raise AssertionError('mock gate failed '+stage)
                def api(method,path,tenant,body):
                    f=active[0]
                    if not f.case.rejected:
                        f.writes+=1;f.write_values.append(f.case.requested);f.ack_sent.set()
                        if f.case.mode=='applied':f.state=f.case.requested
                        elif f.case.mode!='ack-only':f.closed_by_driver.set()
                    return None
                base=types.SimpleNamespace(
                    wait=wait,telemetry=lambda t,d:dict(current),history=lambda t,d,start:list(history),
                    eq=lambda a,b:isinstance(a,(int,float)) and not isinstance(a,bool) and a==b,
                    api=Mock(side_effect=api),report=Mock(),cleanup_rows=Mock())
                binding=('fake-fixture-voucher','fake-child-id',[('fixture-path','fixture-id','fixture-name')])
                with patch.object(p,'Fixture',FakeFixture),patch.object(p,'make_binding',return_value=binding) as setup:
                    p.run_case(base,'fake-tenant','172.31.219.240',c)
                setup.assert_called_once_with(base,'fake-tenant',c)
                base.api.assert_called_once_with('POST','/api/v1/telemetry/datas/pub','fake-tenant',{'device_id':'fake-child-id','value':json.dumps({p.KEY:c.requested},separators=(',',':'))})
                base.cleanup_rows.assert_called_once_with('fake-tenant',c.proto+'-'+c.name,binding[2])
                self.assertTrue(all(f.closed for f in fixtures))
                self.assertEqual(fixtures[0].writes,0 if c.rejected else 1)
                if c.mode not in ('no-wire','applied','ack-only'):
                    self.assertEqual(len(fixtures),2);self.assertEqual(fixtures[1].writes,0)
                else:self.assertEqual(len(fixtures),1)
                self.assertEqual(current['value'],c.requested if c.mode=='applied' else c.baseline)
    def test_runner_guard(self):
        with patch.dict(p.os.environ,{},clear=True):
            with self.assertRaises(AssertionError):p.run_control_cases(None,None,None)
if __name__=='__main__':unittest.main(verbosity=2)
