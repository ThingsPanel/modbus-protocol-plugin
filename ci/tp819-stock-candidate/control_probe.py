"""Test-only isolated stock Modbus legacy gateway compatibility probe.

Uses the already accepted probe.py native tenant API helper, never a direct
MQTT injection. Fixture registers are invented; no physical device target.
No claim of per-point permission, physical execution, or native durable ACK.
"""
from dataclasses import dataclass
import hashlib,ipaddress,json,os,pathlib,re,secrets,socket,struct,subprocess,threading,time

KEY='generic_probe'
UNIT=1
ADDR=100
LAB_NET=ipaddress.ip_network('172.31.219.0/24')
READ_CODES=(1,2,3,4)
WRITE_CODES=(5,6,16)

@dataclass(frozen=True)
class Case:
    name:str
    proto:str
    read_fc:int
    data_type:str
    initial:int
    requested:float
    mode:str='applied'
    equation:str=''
    @property
    def qty(self):return 2 if self.data_type=='int32' else 1
    @property
    def write_fc(self):return 5 if self.data_type=='coil' else (16 if self.qty==2 else 6)
    @property
    def baseline(self):return self.initial*2 if self.equation else self.initial
    @property
    def rejected(self):return self.mode=='no-wire'

CASES=(
    Case('valid-coil','RTU',1,'coil',0,1),
    Case('valid-coil','TCP',1,'coil',0,1),
    Case('valid-u16','RTU',3,'uint16',17,43),
    Case('valid-u16','TCP',3,'uint16',17,43),
    Case('valid-i32','RTU',3,'int32',17,-43),
    Case('valid-i32','TCP',3,'int32',17,-43),
    Case('matched-ack-no-application','TCP',3,'uint16',17,43,'ack-only'),
    Case('bad-ack-crc','RTU',3,'uint16',17,43,'wrong-crc'),
    Case('bad-ack-transaction','TCP',3,'uint16',17,43,'wrong-tx'),
    Case('bad-ack-echo','TCP',3,'uint16',17,43,'wrong-echo'),
    Case('bad-ack-exception','RTU',3,'uint16',17,43,'exception'),
    Case('bad-ack-empty','TCP',3,'uint16',17,43,'empty'),
    Case('no-wire-fc02','RTU',2,'coil',0,1,'no-wire'),
    Case('no-wire-fc04','TCP',4,'uint16',17,43,'no-wire'),
    Case('no-wire-transform','TCP',3,'uint16',17,44,'no-wire',KEY+' * 2'),
    Case('no-wire-fraction','RTU',3,'uint16',17,43.5,'no-wire'),
    Case('no-wire-overflow','TCP',3,'uint16',17,65536,'no-wire'),
)

def exact(sock,n):
    out=bytearray()
    while len(out)<n:
        chunk=sock.recv(n-len(out))
        if not chunk:raise EOFError()
        out.extend(chunk)
    return bytes(out)

def crc16(buf):
    c=65535
    for b in buf:
        c^=b
        for _ in range(8):c=(c>>1)^0xa001 if c&1 else c>>1
    return struct.pack('<H',c)

def wrap(proto,tx,pdu):
    assert proto in ('RTU','TCP')
    return pdu+crc16(pdu) if proto=='RTU' else struct.pack('>HHH',tx,0,len(pdu))+pdu

def parse_frame(sock,proto):
    """Generic fixture, exact bounded RTU/TCP request parsing."""
    if proto=='TCP':
        tx,pid,n=struct.unpack('>HHH',exact(sock,6));assert pid==0 and 6<=n<=260
        pdu=exact(sock,n)
    elif proto=='RTU':
        tx=None;first=exact(sock,2);fc=first[1]
        if fc in READ_CODES+(5,6):
            raw=first+exact(sock,6)
        elif fc==16:
            h=first+exact(sock,5);assert 2<=h[6]<=250
            raw=h+exact(sock,h[6]+2)
        else:raise AssertionError('unsupported request function')
        assert crc16(raw[:-2])==raw[-2:];pdu=raw[:-2]
    else:raise AssertionError('unsupported fixture transport')
    unit,fc,addr,word=struct.unpack('>BBHH',pdu[:6]);assert unit==UNIT
    if fc in READ_CODES+(5,6):assert len(pdu)==6
    elif fc==16:assert 1<=word<=125 and len(pdu)==7+word*2 and pdu[6]==word*2
    else:raise AssertionError('unsupported request function')
    return tx,fc,addr,word,pdu

def read_reply(case,tx,value):
    if case.read_fc in (1,2):
        assert value in (0,1)
        data=bytes([value])
    elif case.data_type=='int32':
        data=struct.pack('>i',value)
    else:data=struct.pack('>H',value)
    return wrap(case.proto,tx,bytes([UNIT,case.read_fc,len(data)])+data)

def validate_write(case,fc,addr,word,pdu):
    assert not case.rejected and fc==case.write_fc and addr==ADDR
    if fc==5:
        assert word in (0,0xff00)
        value=int(word==0xff00)
    elif fc==6:value=word
    else:
        assert word==2 and pdu[6]==4
        value=struct.unpack('>i',pdu[7:])[0]
    assert value==case.requested
    return value

def ack_reply(case,tx,pdu):
    mode=case.mode
    if mode=='empty':return b''
    if mode=='exception':return wrap(case.proto,tx,bytes([UNIT,pdu[1]|0x80,2]))
    echo=bytearray(pdu[:6])
    if mode=='wrong-echo':echo[3]^=1
    if mode=='wrong-tx':
        assert case.proto=='TCP';tx=(tx+1)&0xffff
    out=wrap(case.proto,tx,bytes(echo))
    if mode=='wrong-crc':
        assert case.proto=='RTU';out=out[:-1]+bytes([out[-1]^1])
    return out

class Fixture:
    def __init__(self,ip,voucher,case):
        # No arbitrary hostnames, outside networks, ports or actual devices.
        assert ipaddress.ip_address(ip) in LAB_NET
        self.ip,self.voucher,self.case=ip,voucher,case
        self.state=case.initial;self.reads=0;self.writes=0;self.write_values=[]
        self.lock=threading.Lock();self.stop=threading.Event()
        self.ack_sent=threading.Event();self.closed_by_driver=threading.Event()
        self.errors=[];self.sock=None
        self.thread=threading.Thread(target=self.run,daemon=True)
    def snapshot(self):
        with self.lock:return self.reads,self.writes,self.state,list(self.write_values)
    def reply(self,tx,fc,addr,word,pdu):
        with self.lock:
            if fc in READ_CODES:
                assert (fc,addr,word)==(self.case.read_fc,ADDR,self.case.qty)
                self.reads+=1;return read_reply(self.case,tx,self.state)
            self.writes+=1
            # Independently count *even forbidden* requests; never apply.
            value=validate_write(self.case,fc,addr,word,pdu)
            self.write_values.append(value)
            assert self.writes==1,'unexpected duplicate mutation'
            if self.case.mode=='applied':self.state=value
            return ack_reply(self.case,tx,pdu)
    def run(self):
        try:
            with socket.create_connection((self.ip,1502),timeout=10) as s:
                self.sock=s;s.sendall(self.voucher.encode());s.settimeout(3)
                while not self.stop.is_set():
                    try:tx,fc,addr,word,pdu=parse_frame(s,self.case.proto)
                    except socket.timeout:continue
                    ans=self.reply(tx,fc,addr,word,pdu)
                    if ans:s.sendall(ans)
                    if fc in WRITE_CODES:
                        self.ack_sent.set()
                        if self.case.mode not in ('applied','ack-only'):
                            # Must observe the driver's actual close; no fixture-side close
                            # manufactured as an ACK error result. Empty ACK waits deadline.
                            s.settimeout(24)
                            if s.recv(1)==b'':self.closed_by_driver.set()
                            else:self.errors.append('driver continued after invalid ACK')
                            return
        except (ConnectionResetError,BrokenPipeError,EOFError):
            if self.ack_sent.is_set() and self.case.mode not in ('applied','ack-only'):
                self.closed_by_driver.set()
            elif not self.stop.is_set():self.errors.append('unexpected connection loss')
        except Exception as e:
            if not self.stop.is_set():self.errors.append(type(e).__name__)
        finally:self.sock=None
    def start(self):self.thread.start()
    def close(self):
        self.stop.set()
        s=self.sock
        if s is not None:
            try:s.shutdown(socket.SHUT_RDWR)
            except OSError:pass
        self.thread.join(26)
        assert not self.thread.is_alive() and not self.errors,'fixture failed'

BIND_STAGES=('template','model-rw','gateway-config','child-config','child-heartbeat','gateway-device','child-device','scope-refresh')
CASE_LABELS={c.proto+'-'+c.name for c in CASES}

def fixture_device_number(case,role):
    # Platform display names remain descriptive. CE CreateDeviceReq imposes
    # max=36 on device_number; use deterministic independent synthetic IDs.
    assert role in ('G','C') and case.proto+'-'+case.name in CASE_LABELS
    h=hashlib.sha256(case.name.encode('ascii')).hexdigest()[:12]
    result='TP819-RC-'+case.proto+'-'+h+'-'+role
    assert len(result)<=36
    return result

def sanitized_binding_failure(exc):
    # Extract only bounded numeric status/code from the exact lab_api error
    # format; never concatenate raw exception, path, payload, identity or token.
    if isinstance(exc,RuntimeError):
        m=re.fullmatch(r'(?:POST|PUT|GET) /api/v1/[A-Za-z0-9/_-]+: HTTP ([1-5][0-9]{2}), code (-?[0-9]{1,8}|None)',str(exc))
        if m:return 'HTTP_'+m[1]+' CODE_'+(m[2] if m[2]!='None' else 'NONE')
        m=re.fullmatch(r'(?:POST|PUT|GET) /api/v1/[A-Za-z0-9/_-]+: returned code (-?[0-9]{1,8}|None)',str(exc))
        if m:return 'HTTP_UNKNOWN CODE_'+(m[1] if m[1]!='None' else 'NONE')
    if isinstance(exc,subprocess.CalledProcessError):return 'SUBPROCESS_FAILED'
    if isinstance(exc,AssertionError):return 'ASSERTION_FAILED'
    return 'ERROR_UNCLASSIFIED'

def binding_step(base,label,stage,fn):
    assert label in CASE_LABELS and stage in BIND_STAGES
    try:result=fn()
    except Exception as e:
        print('FAIL_BINDING '+label+' '+stage+' '+sanitized_binding_failure(e),flush=True)
        raise
    base.report(label,'binding-'+stage)
    return result

def make_binding(base,tenant,case):
    label=case.proto+'-'+case.name
    name='TP819-RAW-CONTROL-'+label;typ='MODBUS_'+case.proto
    command={'FunctionCode':case.read_fc,'StartingAddress':ADDR,'Quantity':case.qty,
             'Endianess':'BIG','Interval':5,'DataType':case.data_type,
             'DataIdentifierListStr':KEY,'EquationListStr':case.equation,'DecimalPlacesListStr':''}
    gcn=name+'-gateway-cfg';cn=name+'-child-cfg';gn=name+'-gateway';dn=name+'-child'
    gnumber=fixture_device_number(case,'G');dnumber=fixture_device_number(case,'C')
    assert len(name)<=255 and max(len(gcn),len(cn))<=99 and max(len(gn),len(dn))<=255
    assert len(gnumber)<=36 and len(dnumber)<=36 and gnumber!=dnumber
    tid=binding_step(base,label,'template',lambda:base.create('/api/v1/device/template',tenant,name,{'name':name,'description':'Disposable generic synthetic legacy control compatibility only'}))
    # Explicit test owner RW grants; not a CE per-point security proof.
    binding_step(base,label,'model-rw',lambda:base.api('POST','/api/v1/device/model/telemetry',tenant,{'data_identifier':KEY,'data_name':KEY,'unit':'W','data_type':'Number','read_write_flag':'RW','description':'Generic synthetic compatibility fixture','device_template_id':tid}))
    gc=binding_step(base,label,'gateway-config',lambda:base.create('/api/v1/device_config',tenant,gcn,{'name':gcn,'device_type':'2','protocol_type':typ,'device_conn_type':'A','voucher_type':'REG_PKG'}))
    cc=binding_step(base,label,'child-config',lambda:base.create('/api/v1/device_config',tenant,cn,{'name':cn,'device_type':'3','protocol_type':typ,'device_conn_type':'A','device_template_id':tid,'protocol_config':json.dumps({'CommandRawList':[command]})}))
    binding_step(base,label,'child-heartbeat',lambda:base.api('PUT','/api/v1/device_config',tenant,{'id':cc,'other_config':json.dumps({'heartbeat':120,'online_timeout':0})}))
    voucher='TP819-CONTROL-'+secrets.token_hex(12)
    gv=json.dumps({'reg_pkg':voucher},separators=(',',':'));assert len(gv)<=500
    gid=binding_step(base,label,'gateway-device',lambda:base.create('/api/v1/device',tenant,gn,{'name':gn,'device_number':gnumber,'device_config_id':gc,'voucher':gv}))
    did=binding_step(base,label,'child-device',lambda:base.create('/api/v1/device',tenant,dn,{'name':dn,'device_number':dnumber,'parent_id':gid,'device_config_id':cc,'sub_device_addr':str(UNIT)}))
    cleanup=[('/api/v1/device',did,dn),('/api/v1/device',gid,gn),('/api/v1/device_config',cc,cn),('/api/v1/device_config',gc,gcn),('/api/v1/device/template',tid,name)]
    binding_step(base,label,'scope-refresh',lambda:subprocess.run(['python3','tools/scope_sync.py','once','--stack-dir',base.os.getcwd()],check=True,stdout=subprocess.DEVNULL))
    base.report(label,'legacy-rw-binding')
    return voucher,did,cleanup

def submit_once(base,tenant,did,case):
    # Actual legacy tenant route (backend send/admission, not execution).
    try:
        base.api('POST','/api/v1/telemetry/datas/pub',tenant,{'device_id':did,'value':json.dumps({KEY:case.requested},separators=(',',':'))})
        return 'api-admitted'
    except RuntimeError as e:
        # Exact 4xx only; never interpret unknown backend failure or timeout
        # as an authorization denial. No automatic repeat.
        if case.rejected and re.fullmatch(r'POST /api/v1/telemetry/datas/pub: (?:HTTP (?:400|403|404|422), code [A-Za-z0-9]+|returned code (?:400|403|404|422))',str(e)):
            return 'api-rejected-4xx'
        raise

def values_only(base,tenant,did,start,allowed):
    rows=base.history(tenant,did,start);now=base.telemetry(tenant,did)
    assert rows and now
    assert all(any(base.eq(r.get('value'),v) for v in allowed) for r in rows)
    assert any(base.eq(now.get('value'),v) for v in allowed)
    return rows,now

def fresh_baseline(base,tenant,did,before,expected):
    now=base.telemetry(tenant,did)
    return now.get('ts') is not None and now['ts']!=before['ts'] and base.eq(now.get('value'),expected)

def run_case(base,tenant,ip,case):
    label=case.proto+'-'+case.name
    voucher,did,rows=make_binding(base,tenant,case)
    start=int(time.time())-2
    fixture=Fixture(ip,voucher,case);fixture.start()
    try:
        base.wait(label,'baseline-current',lambda:base.eq(base.telemetry(tenant,did).get('value'),case.baseline),100)
        base.wait(label,'baseline-history',lambda:any(base.eq(r.get('value'),case.baseline) for r in base.history(tenant,did,start)),100)
        baseline=fixture.snapshot();assert baseline[1]==0 and baseline[2]==case.initial
        before=base.telemetry(tenant,did);assert before.get('ts') is not None and base.eq(before.get('value'),case.baseline)
        outcome=submit_once(base,tenant,did,case);base.report(label,outcome)
        if case.rejected:
            base.wait(label,'no-wire-fresh-polls',lambda:fixture.snapshot()[0]>=baseline[0]+3 or fixture.snapshot()[1]>0,40)
            assert fixture.snapshot()[1]==0 and fixture.snapshot()[2]==case.initial
            base.wait(label,'no-wire-fresh-measurement',lambda:fresh_baseline(base,tenant,did,before,case.baseline),30)
            values_only(base,tenant,did,start,[case.baseline]);base.report(label,'zero-wire-not-point-authorization')
        else:
            assert outcome=='api-admitted'
            base.wait(label,'write-and-ack-attempt',lambda:fixture.ack_sent.is_set() or bool(fixture.errors),45)
            reads,writes,state,seen=fixture.snapshot()
            assert fixture.ack_sent.is_set() and not fixture.errors and writes==1 and seen==[case.requested]
            base.report(label,'one-exact-wire-write')
            if case.mode=='applied':
                assert state==case.requested
                base.wait(label,'independent-measured-current',lambda:base.eq(base.telemetry(tenant,did).get('value'),case.requested),90)
                base.wait(label,'independent-measured-history',lambda:any(base.eq(r.get('value'),case.requested) for r in base.history(tenant,did,start)),90)
                values_only(base,tenant,did,start,[case.baseline,case.requested])
                assert fixture.snapshot()[0]>reads and fixture.snapshot()[1]==1
                base.report(label,'matched-ack-and-independent-poll')
            elif case.mode=='ack-only':
                base.wait(label,'ack-only-fresh-polls',lambda:fixture.snapshot()[0]>=reads+3,40)
                assert fixture.snapshot()[1]==1 and fixture.snapshot()[2]==case.initial
                base.wait(label,'ack-only-fresh-measurement',lambda:fresh_baseline(base,tenant,did,before,case.baseline),30)
                values_only(base,tenant,did,start,[case.baseline])
                base.report(label,'matched-ack-no-applied-no-false-telemetry')
            else:
                base.wait(label,'invalid-ack-driver-close',lambda:fixture.closed_by_driver.is_set() or bool(fixture.errors),40)
                assert fixture.closed_by_driver.is_set() and not fixture.errors
                assert fixture.snapshot()[1]==1 and fixture.snapshot()[2]==case.initial
                base.report(label,'invalid-ack-driver-close-no-retry')
                fixture.close()
                before_reconnect=base.telemetry(tenant,did);assert before_reconnect.get('ts') is not None and base.eq(before_reconnect.get('value'),case.baseline)
                # New independent fresh sensor polls (same measured baseline,
                # zero mutation). Never send a second command.
                fixture=Fixture(ip,voucher,case);fixture.start()
                base.wait(label,'recovery-polls',lambda:fixture.snapshot()[0]>=3,90)
                assert fixture.snapshot()[1]==0 and fixture.snapshot()[2]==case.initial
                base.wait(label,'recovery-fresh-measurement',lambda:fresh_baseline(base,tenant,did,before_reconnect,case.baseline),30)
                values_only(base,tenant,did,start,[case.baseline])
                base.report(label,'invalid-ack-no-false-telemetry')
    finally:
        fixture.close()
    base.cleanup_rows(tenant,label,rows)
    base.report(label,'legacy-compatibility-case-complete')

def run_control_cases(base,tenant,ip):
    # Runtime action confined to disposable official hosted-runner stock stack.
    assert os.environ.get('GITHUB_ACTIONS')=='true'
    assert os.environ.get('GITHUB_REPOSITORY')=='ThingsPanel/modbus-protocol-plugin'
    assert os.environ.get('RUNNER_OS')=='Linux' and os.environ.get('RUNNER_ARCH')=='X64'
    assert os.getuid()==0 and re.fullmatch(r'tp819-ci-[0-9]+-[0-9]+',os.environ['TP819_PROJECT'])
    assert pathlib.Path.cwd().resolve()==pathlib.Path(os.environ['TP819_LAB_DIR']).resolve()==pathlib.Path(os.environ['RUNNER_TEMP'])/os.environ['TP819_PROJECT']/'stack'
    assert base.KEY==KEY and ipaddress.ip_address(ip) in LAB_NET
    for c in CASES:
        try:run_case(base,tenant,ip,c)
        except Exception:
            print('FAIL_GATE '+c.proto+'-'+c.name+' compatibility-failed',flush=True)
            raise
    print('PASS synthetic legacy raw compatibility and ACK/measurement separation; NOT CE point authorization, real hardware, or official publication',flush=True)
