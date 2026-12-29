"""Reuse the previously passed generic wire fixture, with genuine official release pins."""
from probe import *
from official import activate,OLD,IMAGE,BINARY
import hashlib
import probe
import control_probe
import collections

def ready(admin,install_id,version):
    endpoint='/api/v1/plugin/installs/'+install_id
    def enabled():
        row=api('GET',endpoint,admin)
        if row['state']=='failed':
            raise AssertionError('failed; no rollback or retry attempted')
        return row['state']=='enabled' and row.get('health')=='ok' and row['version']==version and row['plugin_id']=='modbus'
    wait('install-candidate','exact-image',enabled,300)
    ledger=json.loads(subprocess.check_output(['docker','exec','tp-agent-'+PROJECT,'cat','/run/agent/state/state.json.activation']))
    rec=ledger['instances']['modbus']; assert rec['start_intent'] is True and rec['started'] is True and rec.get('revoked',False) is False
    cid=rec['container_id']; x,=json.loads(subprocess.check_output(['docker','inspect',cid]))
    assert x['Id']==cid and x['Image']==(IMAGE if version=='1.0.4' else OLD['entry']['image_id']) and x['State']['Running']
    h=x['HostConfig']; assert x['Config']['User']=='65534:65534' and h['ReadonlyRootfs'] and not h['Privileged']
    assert 'ALL' in h.get('CapDrop',[]) and not h.get('CapAdd') and any(s.startswith('no-new-privileges') for s in h.get('SecurityOpt',[]))
    assert x['Config']['Entrypoint']==['/app/tp-plugin-modbus']
    if version=='1.0.4':
        assert hashlib.sha256(subprocess.check_output(['docker','exec',cid,'cat','/app/tp-plugin-modbus'])).hexdigest()==BINARY
    ip=x['NetworkSettings']['Networks'][NETWORK]['IPAddress']; assert ipaddress.ip_address(ip) in LOOPBACK
    report('install-candidate','exact-image')
    return ip,api('GET',endpoint,admin),cid

def initial(admin,version):
    hits=[e for e in api('GET','/api/v1/plugin/catalog',admin) if e['id']=='modbus']
    assert len(hits)==1 and hits[0]['version']==version and not hits[0].get('installation')
    created=api('POST','/api/v1/plugin/installs',admin,{'plugin_id':'modbus','config':{}},headers={'Idempotency-Key':PROJECT+'-signed-modbus'})
    return created['id'],ready(admin,created['id'],version)

def watcher(action):
    opts={'stop':['--state-dir',os.path.join(os.getcwd(),'.tp-agent')],
          'once':['--stack-dir',os.getcwd()],
          'ensure':['--stack-dir',os.getcwd(),'--state-dir',os.path.join(os.getcwd(),'.tp-agent'),'--interval','5']}
    code=['python3','tools/scope_sync.py',action]+opts[action]
    status=subprocess.check_output(code,text=True).strip()
    if action=='ensure':
        for _ in range(11):
            if status in ('started','running'):break
            assert status=='busy';time.sleep(5);status=subprocess.check_output(code,text=True).strip()
        assert status in ('started','running')
def binding_snapshot(tenant,cleanup):
    rows=[]
    for path,oid,name in cleanup:
        hits=[x for x in api('GET',path,tenant,query={'name':name,'page':1,'page_size':20})['list'] if x['id']==oid]
        assert len(hits)==1
        # Stable relationship/config identity keys, no online/status/updated timestamps.
        obj=hits[0]
        rows.append({k:obj[k] for k in ('id','name','device_number','parent_id','device_config_id','device_template_id','sub_device_addr','protocol_type','device_type','protocol_config') if k in obj})
        if path=='/api/v1/device/template':
            models=api('GET','/api/v1/device/model/telemetry',tenant,query={'device_template_id':oid,'page':1,'page_size':20})
            items=[x for x in models['list'] if x.get('data_identifier')==KEY]
            assert models['total']==1 and len(items)==1 and items[0].get('id')
            rows.append({k:items[0][k] for k in ('id','device_template_id','data_identifier','data_name','unit','data_type','read_write_flag') if k in items[0]})
    return rows

def good(tenant,ip,proto,voucher,did,start,value):
    f=Fixture(ip,voucher,proto,value); f.start()
    try:
        wait(proto,'new-telemetry',lambda:eq(telemetry(tenant,did).get('value'),value))
        wait(proto,'new-telemetry',lambda:any(eq(r.get('value'),value) for r in history(tenant,did,start)))
    finally:f.close()

def main():
    mode=sys.argv[1];assert mode in ('fresh','reapply')
    admin,tenant=init()
    install_id,(ip,row,cid)=initial(admin,'1.0.4' if mode=='fresh' else '1.0.2')
    watcher('stop')
    if mode=='fresh':
        for proto in ('RTU','TCP'):run_probe(tenant,ip,proto)
        control_probe.run_control_cases(probe,tenant,ip)
    else:
        # Both bindings and genuine historical rows are created against signed 1.0.2.
        all_bindings={}
        for proto,old in (('RTU',21),('TCP',31)):
            voucher,did,cleanup=make_binding(tenant,proto)
            start=int(time.time())-10
            good(tenant,ip,proto,voucher,did,start,old)
            time.sleep(8)
            rows=history(tenant,did,start)
            assert rows and all(eq(x.get('value'),old) for x in rows)
            all_bindings[proto]=(voucher,did,cleanup,start,old,binding_snapshot(tenant,cleanup),collections.Counter(stable_hist(rows)))
        report('reapply','old-version')
        # Change only official catalog + unmodified Agent via standard installer start helper; no direct state mutation.
        activate()
        report('reapply','official-default-v113-signed-preload')
        watcher('ensure')
        def new_catalog():
            hits=[e for e in api('GET','/api/v1/plugin/catalog',admin) if e['id']=='modbus']
            return len(hits)==1 and hits[0]['version']=='1.0.4'
        wait('reapply','new-version',new_catalog)
        endpoint='/api/v1/plugin/installs/'+install_id
        before=api('GET',endpoint,admin)
        assert before['id']==install_id and before['generation']==row['generation'] and before['version']=='1.0.2'
        # On pinned CE this is the documented implementation's normal reconfiguration path,
        # not the separate system-operations UI upgrade endpoint (not present in exact CE source).
        update=api('PUT',endpoint+'/config',admin,{'config':before['config']})
        assert update['id']==install_id
        ip2,newrow,newcid=ready(admin,install_id,'1.0.4')
        assert newrow['id']==row['id'] and newrow['generation']>row['generation'] and newcid!=cid
        assert newrow['config']==row['config'] and newrow['secrets_set']==row['secrets_set']
        report('reapply','new-version')
        watcher('stop')
        for proto,(voucher,did,cleanup,start,old,binding,history_before) in all_bindings.items():
            assert binding_snapshot(tenant,cleanup)==binding
            report(proto,'preserved-bindings')
            assert history_before<=collections.Counter(stable_hist(history(tenant,did,start)))
            report(proto,'preserved-history')
            watcher('once')
            baseline=42 if proto=='RTU' else 62; recovered=84 if proto=='RTU' else 124
            allowed=[old]
            for i,kind in enumerate(('bad-crc','wrong-unit') if proto=='RTU' else ('wrong-fc','wrong-unit')):
                v=baseline+i;allowed.append(v)
                assert_negative(tenant,ip2,proto,voucher,did,start,v,allowed,kind)
            good(tenant,ip2,proto,voucher,did,start,recovered)
            report(proto,'new-telemetry')
            final=history(tenant,did,start)
            assert history_before<=collections.Counter(stable_hist(final))
            assert all(any(eq(x.get('value'),v) for v in allowed+[recovered]) for x in final)
            assert all(any(eq(x.get('value'),v) for x in final) for v in allowed+[recovered])
            assert binding_snapshot(tenant,cleanup)==binding
            report(proto,'preserved-history')
            cleanup_rows(tenant,proto,cleanup)
        # Representative new synthetic RW binding, not an existing-RW migration claim.
        c=next(c for c in control_probe.CASES if c.proto=='TCP' and c.name=='valid-u16')
        control_probe.run_case(probe,tenant,ip2,c)
        report('reapply','representative-new-rw-binding')
    api('POST','/api/v1/plugin/installs/'+install_id+'/disable',admin,{})
    def disabled():
        row=api('GET','/api/v1/plugin/installs/'+install_id,admin)
        return row.get('desired')=='disabled' and row.get('state')=='installed'
    wait('install-candidate','cleanup',disabled,90)
    report('install-candidate','cleanup')
    report('official-default',mode+'-complete')
if __name__=='__main__':main()
