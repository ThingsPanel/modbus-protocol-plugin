"""Generic synthetic gateway fixture: genuine tenant current/history + malformed response rejection."""
from lab_api import api, init
import ipaddress, json, math, os, pathlib, secrets, socket, struct, subprocess, sys, threading, time, urllib.error, urllib.request

KEY='generic_probe'
ADDR=100
UNIT=1
QTY=1
BAD_VALUE=777
PROJECT=os.environ['TP819_PROJECT']
NETWORK=PROJECT+'_thingspanel_network'
LOOPBACK=ipaddress.ip_network('172.31.219.0/24')
ERRORS=(RuntimeError,TimeoutError,urllib.error.URLError)
def report(proto,stage): print('PASS '+proto+' '+stage,flush=True)
def wait(proto,stage,fn,timeout=150):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        try:
            if fn(): return
        except ERRORS: pass
        time.sleep(2)
    print('FAIL_GATE '+proto+' '+stage,flush=True)
    raise RuntimeError('gate timeout')
def install(admin,receipt):
    catalog=api('GET','/api/v1/plugin/catalog',admin)
    hits=[e for e in catalog if e['id']=='modbus']
    assert len(hits)==1 and hits[0]['version']=='1.0.4' and not hits[0].get('installation')
    created=api('POST','/api/v1/plugin/installs',admin,{'plugin_id':'modbus','config':{}},headers={'Idempotency-Key':PROJECT+'-modbus-candidate'})
    install_id=created['id']
    def enabled():
        x=api('GET','/api/v1/plugin/installs/'+install_id,admin)
        if x.get('state') in ('failed','error','disabled'):
            raise AssertionError('installation failed')
        return x.get('state')=='enabled' and x.get('health')=='ok' and x.get('version')=='1.0.4'
    wait('install-candidate','exact-image',enabled,300)
    ledger=json.loads(subprocess.check_output(['docker','exec','tp-agent-'+PROJECT,'cat','/run/agent/state/state.json.activation']))
    rec=ledger['instances']['modbus']; assert rec['start_intent'] is True and rec['started'] is True and not rec.get('revoked')
    cid=rec['container_id']; x,=json.loads(subprocess.check_output(['docker','inspect',cid]))
    assert x['Id']==cid and x['Image']==receipt['image_id'] and x['State']['Running']
    h=x['HostConfig']; assert x['Config']['User']=='65534:65534' and h['ReadonlyRootfs'] is True and h['Privileged'] is False
    assert 'ALL' in h.get('CapDrop',[]) and not h.get('CapAdd') and any(s.startswith('no-new-privileges') for s in h.get('SecurityOpt',[]))
    ip=x['NetworkSettings']['Networks'][NETWORK]['IPAddress']; assert ipaddress.ip_address(ip) in LOOPBACK
    report('install-candidate','exact-image')
    return ip,install_id

def exact(sock,n):
    acc=b''
    while len(acc)<n:
        data=sock.recv(n-len(acc))
        if not data:raise EOFError()
        acc+=data
    return acc
def crc16(buf):
    crc=65535
    for b in buf:
        crc^=b
        for _ in range(8):crc=(crc>>1)^0xa001 if crc&1 else crc>>1
    return struct.pack('<H',crc)
def req(sock,proto):
    if proto=='RTU':
        raw=exact(sock,8); assert crc16(raw[:6])==raw[6:]
        unit,fc,addr,n=struct.unpack('>BBHH',raw[:6]); tx=None
    else:
        raw=exact(sock,12); tx,pid,length,unit,fc,addr,n=struct.unpack('>HHHBBHH',raw)
        assert pid==0 and length==6
    assert (unit,fc,addr,n)==(UNIT,3 if proto=='RTU' else 4,ADDR,QTY)
    return tx,fc
def response(proto,tx,fc,value,bad_kind=None):
    assert bad_kind in (None,'wrong-unit','bad-crc','wrong-fc')
    assert bad_kind!='bad-crc' or proto=='RTU'
    assert bad_kind!='wrong-fc' or proto=='TCP'
    # Wrong-unit and wrong-FC frames have valid CRC/MBAP length; bad-CRC
    # deliberately keeps all other response identity and payload bits valid.
    data=struct.pack('>BBBH',UNIT+1 if bad_kind=='wrong-unit' else UNIT,3 if bad_kind=='wrong-fc' else fc,2,value)
    if proto=='RTU':
        wire=data+crc16(data)
        if bad_kind=='bad-crc':wire=wire[:-1]+bytes([wire[-1]^1])
        return wire
    header=struct.pack('>HHH',tx,0,len(data))
    return header+data

class Fixture:
    def __init__(self,ip,voucher,proto,value,bad_kind=None):
        assert ipaddress.ip_address(ip) in LOOPBACK
        self.ip,self.voucher,self.proto,self.value=ip,voucher,proto,value
        self.bad_kind=bad_kind
        self.stop=threading.Event(); self.bad=threading.Event(); self.bad_sent=threading.Event(); self.closed_by_driver=threading.Event(); self.errors=[]
        self.thread=threading.Thread(target=self.run,daemon=True)
    def run(self):
        try:
            with socket.create_connection((self.ip,1502),timeout=10) as s:
                s.sendall(self.voucher.encode()); s.settimeout(3)
                while not self.stop.is_set():
                    try:tx,fc=req(s,self.proto)
                    except socket.timeout:continue
                    if self.bad.is_set():
                        assert self.bad_kind is not None
                        s.sendall(response(self.proto,tx,fc,BAD_VALUE,self.bad_kind)); self.bad_sent.set()
                        s.settimeout(15)
                        # Must actually observe driver's close, not merely close own socket.
                        if s.recv(1)==b'':self.closed_by_driver.set()
                        else:self.errors.append('driver continued after unrelated response')
                        return
                    s.sendall(response(self.proto,tx,fc,self.value))
        except (ConnectionResetError,BrokenPipeError):
            if self.bad_sent.is_set():self.closed_by_driver.set()
            elif not self.stop.is_set():self.errors.append('connection lost')
        except Exception as e:
            if not self.stop.is_set():self.errors.append(type(e).__name__)
    def start(self):self.thread.start()
    def close(self):
        self.stop.set();self.thread.join(20)
        assert not self.thread.is_alive() and not self.errors

def create(endpoint,tenant,name,payload):
    r=api('POST',endpoint,tenant,payload)
    if isinstance(r,dict) and r.get('id'):return r['id']
    rows=api('GET',endpoint,tenant,query={'name':name,'page':1,'page_size':20})['list']
    hits=[x for x in rows if x['name']==name]; assert len(hits)==1
    return hits[0]['id']

def make_binding(tenant,proto):
    name='TP819-GENERIC-'+proto; typ='MODBUS_RTU' if proto=='RTU' else 'MODBUS_TCP';fc=3 if proto=='RTU' else 4
    command={'FunctionCode':fc,'StartingAddress':ADDR,'Quantity':QTY,'Endianess':'BIG','Interval':5,'DataType':'uint16','DataIdentifierListStr':KEY,'EquationListStr':'','DecimalPlacesListStr':''}
    tid=create('/api/v1/device/template',tenant,name,{'name':name,'description':'Disposable generic synthetic probe only, no template package'})
    api('POST','/api/v1/device/model/telemetry',tenant,{'data_identifier':KEY,'data_name':KEY,'unit':'W','data_type':'Number','read_write_flag':'R','description':'Generic synthetic fixture','device_template_id':tid})
    gcn=name+'-gateway-cfg';gc=create('/api/v1/device_config',tenant,gcn,{'name':gcn,'device_type':'2','protocol_type':typ,'device_conn_type':'A','voucher_type':'REG_PKG'})
    cn=name+'-child-cfg';cc=create('/api/v1/device_config',tenant,cn,{'name':cn,'device_type':'3','protocol_type':typ,'device_conn_type':'A','device_template_id':tid,'protocol_config':json.dumps({'CommandRawList':[command]})})
    api('PUT','/api/v1/device_config',tenant,{'id':cc,'other_config':json.dumps({'heartbeat':120,'online_timeout':0})})
    voucher='TP819-GENERIC-'+secrets.token_hex(12)
    gn=name+'-gateway';gid=create('/api/v1/device',tenant,gn,{'name':gn,'device_number':gn,'device_config_id':gc,'voucher':json.dumps({'reg_pkg':voucher},separators=(',',':'))})
    dn=name+'-child';did=create('/api/v1/device',tenant,dn,{'name':dn,'device_number':dn,'parent_id':gid,'device_config_id':cc,'sub_device_addr':str(UNIT)})
    cleanup=[('/api/v1/device',did,dn),('/api/v1/device',gid,gn),('/api/v1/device_config',cc,cn),('/api/v1/device_config',gc,gcn),('/api/v1/device/template',tid,name)]
    subprocess.run(['python3','tools/scope_sync.py','once','--stack-dir',os.getcwd()],check=True,stdout=subprocess.DEVNULL)
    report(proto,'bind')
    return voucher,did,cleanup

def telemetry(tenant,did):
    values=api('GET','/api/v1/telemetry/datas/current/'+did,tenant)
    hits=[r for r in values if r.get('device_id')==did and r.get('key')==KEY and r.get('ts') is not None]
    assert len(hits)<=1
    return hits[0] if hits else {}
def history(tenant,did,start):
    rows=api('GET','/api/v1/telemetry/datas/history',tenant,query={'device_id':did,'key':KEY,'start_time':start,'end_time':int(time.time())+2})
    return [r for r in rows if r.get('device_id')==did and r.get('key')==KEY]
def eq(a,b):return isinstance(a,(int,float)) and not isinstance(a,bool) and math.isclose(a,b,abs_tol=1e-7)
def stable_hist(rows):return sorted(json.dumps(x,sort_keys=True,separators=(',',':')) for x in rows)
def cleanup_rows(tenant,proto,rows):
    for path,oid,name in rows:
        api('DELETE',path+'/'+oid,tenant)
        def absent():
            d=api('GET',path,tenant,query={'name':name,'page':1,'page_size':20})
            all_rows=d['list'];total=d['total']
            if all_rows is None:return total==0
            return isinstance(total,int) and total==len(all_rows) and not any(r.get('id')==oid for r in all_rows)
        wait(proto,'cleanup',absent,90)
    report(proto,'cleanup')
def assert_negative(tenant,ip,proto,voucher,did,start,baseline,allowed,bad_kind):
    fixture=Fixture(ip,voucher,proto,baseline,bad_kind); fixture.start()
    try:
        wait(proto,bad_kind+'-baseline-current',lambda:eq(telemetry(tenant,did).get('value'),baseline))
        report(proto,bad_kind+'-baseline-current')
        wait(proto,bad_kind+'-baseline-history',lambda:any(eq(r.get('value'),baseline) for r in history(tenant,did,start)))
        report(proto,bad_kind+'-baseline-history')
        fixture.bad.set()
        wait(proto,bad_kind+'-invalid-wire',lambda:fixture.bad_sent.is_set() and fixture.closed_by_driver.is_set() and not fixture.errors,40)
        report(proto,bad_kind+'-invalid-wire')
    finally:
        fixture.close()
    # Allow asynchronous ingestion of already valid baseline values to settle.
    time.sleep(8)
    before=telemetry(tenant,did); rows=history(tenant,did,start)
    assert eq(before.get('value'),baseline) and rows
    assert all(any(eq(r.get('value'),v) for v in allowed) for r in rows)
    assert all(any(eq(r.get('value'),v) for r in rows) for v in allowed)
    old=stable_hist(rows)
    for _ in range(4):
        time.sleep(3)
        now=telemetry(tenant,did); current=history(tenant,did,start)
        assert now.get('ts')==before.get('ts') and eq(now.get('value'),baseline) and stable_hist(current)==old, 'invalid response changed telemetry'
    report(proto,bad_kind+'-invalid-no-current-or-history')

def run_probe(tenant,ip,proto):
    baseline=42 if proto=='RTU' else 62; recovered=84 if proto=='RTU' else 124
    kinds=('bad-crc','wrong-unit') if proto=='RTU' else ('wrong-fc','wrong-unit')
    voucher,did,cleanup=make_binding(tenant,proto)
    start=int(time.time())-10
    # Each malformed frame is sent over a distinct session. First prove a
    # different valid current/history value on normal reconnect, then send
    # that case's bad frame and independently prove no data change.
    allowed=[]
    for i,bad_kind in enumerate(kinds):
        v=baseline+i; allowed.append(v)
        assert_negative(tenant,ip,proto,voucher,did,start,v,allowed,bad_kind)
    recovery=Fixture(ip,voucher,proto,recovered); recovery.start()
    try:
        wait(proto,'recovery-current',lambda:eq(telemetry(tenant,did).get('value'),recovered))
        report(proto,'recovery-current')
        wait(proto,'recovery-history',lambda:any(eq(r.get('value'),recovered) for r in history(tenant,did,start)))
        seen=history(tenant,did,start); wanted=allowed+[recovered]
        assert all(any(eq(r.get('value'),v) for r in seen) for v in wanted)
        assert all(any(eq(r.get('value'),v) for v in wanted) for r in seen)
        report(proto,'recovery-history')
    finally:recovery.close()
    cleanup_rows(tenant,proto,cleanup)

def main():
    receipt=json.loads(pathlib.Path(sys.argv[1]).read_text())
    assert receipt['source_commit']=='105d44d8ff61e77c9dac24293d8685eef4713d48' and receipt['test_only'] is True
    admin,tenant=init(); ip,install_id=install(admin,receipt)
    # Match the previously accepted isolated harness: stop watcher after activation,
    # then use explicit official one-shot reconciliation for each fixture.
    subprocess.run(['python3','tools/scope_sync.py','stop','--state-dir',os.path.join(os.getcwd(),'.tp-agent')],check=True,stdout=subprocess.DEVNULL)
    for proto in ('RTU','TCP'):
        try:run_probe(tenant,ip,proto)
        except Exception:
            print('FAIL_GATE '+proto+' probe-failed',flush=True);raise
    from control_probe import run_control_cases
    run_control_cases(sys.modules[__name__],tenant,ip)
    # Explicit normal disable; outer runner cleanup removes disposable stack even on an earlier failure.
    api('POST','/api/v1/plugin/installs/'+install_id+'/disable',admin,{})
    def disabled():
        row=api('GET','/api/v1/plugin/installs/'+install_id,admin)
        return row.get('desired')=='disabled' and row.get('state')=='installed'
    wait('install-candidate','cleanup',disabled,90)
    report('install-candidate','cleanup')
if __name__=='__main__':main()
