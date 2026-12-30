"""Normal owner login in dedicated no-external-network lab only; no devices/models/providers created."""
import json,os,pathlib,re,secrets,sys,urllib.request,urllib.error,urllib.parse,uuid
BASE='http://127.0.0.1:58145'; NATIVE='http://127.0.0.1:58140'
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kw): return None
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
def call(base,method,path,token=None,body=None,query=None,expect=200,native=False,extra=None,raw=False):
    assert base in (BASE,NATIVE) and path.startswith('/api/') and not path.startswith('//')
    headers={'Accept':'application/json'}
    if extra:headers.update(extra)
    if token: headers['Authorization' if native else 'x-token']=('Bearer '+token if native else token)
    if body is not None: headers['Content-Type']='application/json'
    if query:path+='?'+urllib.parse.urlencode(query)
    req=urllib.request.Request(base+path,method=method,headers=headers,data=None if body is None else json.dumps(body).encode())
    try:
        with opener.open(req,timeout=15) as response:
            status=response.status; meta=dict(response.headers); result=json.loads(response.read(4<<20))
    except urllib.error.HTTPError as error:
        status=error.code; meta={}; result={}
    except Exception: raise SystemExit('private API unavailable')
    if status not in (expect if isinstance(expect,tuple) else (expect,)): raise SystemExit(f'Unexpected HTTP {status} for {method} {path.split("?")[0]} (expected {expect})')
    if raw:return status,meta,result
    if status!=200:return {}
    if not isinstance(result,dict):raise SystemExit('private API malformed')
    if 'code' in result and result['code'] not in (0,200,'0','200'):raise SystemExit(f'Application denial for {method} {path.split("?")[0]}')
    return result.get('data',result)
def login(creds):
    data=call(BASE,'POST','/api/v1/login',body=creds)
    if not isinstance(data,dict) or not data.get('token'):raise SystemExit('login lacked actual token')
    return data['token']
def user_id(admin,email):
    data=call(BASE,'GET','/api/v1/user',admin,query={'email':email,'page':1,'page_size':10})
    rows=data.get('list',[]) if isinstance(data,dict) else (data or [])
    hits=[r for r in rows if r.get('email')==email and r.get('authority')=='TENANT_ADMIN']
    if len(hits)!=1 or not re.fullmatch('[0-9a-f]{8}',hits[0].get('tenant_id','')):raise SystemExit('owner identity is not exact TENANT_ADMIN')
    return hits[0]['tenant_id']
def save(p,raw):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as f:json.dump(raw,f)
def setup(folder):
    version=call(BASE,'GET','/api/v1/sys_version')
    assert version.get('version')=='v1.4.9'
    state=call(BASE,'GET','/api/v1/tenant/setup-state')
    if not isinstance(state,dict) or state.get('has_admin') is not False:raise SystemExit('not fresh official initial setup')
    creds={label:{'email':f'tp819-native-{label}@example.invalid','password':'Aa9!'+secrets.token_hex(12)} for label in ('admin','owner','foreign')}
    save(folder/'login.private.json',creds)
    data=call(BASE,'POST','/api/v1/tenant/super-admin/init',body={**creds['admin'],'confirm_password':creds['admin']['password']})
    if not data.get('token'):raise SystemExit('official admin initialization did not return token')
    admin=login(creds['admin'])
    result={'admin':{'token':admin}}
    for label,phone in [('owner','2025550100'),('foreign','2025550101')]:
        c=creds[label]
        call(BASE,'POST','/api/v1/user',admin,{**c,'name':'TP819 Native Lab '+label,'phone_number':phone,'remark':'isolated local native Modbus test only'})
        result[label]={'token':login(c),'raw_tenant':user_id(admin,c['email'])}
        result[label]['native_tenant']=str(uuid.uuid5(uuid.NAMESPACE_OID,'thingspanel/community/tenant/'+result[label]['raw_tenant']))
    if result['owner']['raw_tenant']==result['foreign']['raw_tenant']:raise SystemExit('owner and foreign tenant collision')
    save(folder/'owners.private.json',result)
    print('PASS actual official backend v1.4.9 normal initial setup and two separate TENANT_ADMIN users; no plugin/device/template setup')
def native(folder):
    result=json.loads((folder/'owners.private.json').read_text())
    # Verify native authenticated read-only routes only; never create a provider/model/device.
    call(NATIVE,'GET','/api/v2/devices',expect=401,native=True)
    for k in ('owner','foreign'):
        for path in ('/api/v2/devices','/api/v2/device-access-templates'):
            data=call(NATIVE,'GET',path,result[k]['token'],native=True)
            if not isinstance(data,(dict,list)):raise SystemExit('native read-only response not structured')
    print('PASS actual native Encore owner GET devices/templates and foreign ordinary tenant own-scope read; no unauthenticated access')
    digest=json.loads(pathlib.Path(os.environ['TP819_BUILD_RESULT']).read_text())['image_archive_sha256']
    expected={'id':'cbe20c74-ef5e-5245-81cd-409ad2832c91','version':'0.0.1+'+digest,'schemaDigest':'5a70a0075de6592972e8ee0ffd65a6955d02adf862cd744d9e87f151e2066ac4','protocols':['MODBUS_TCP'],'deviceKinds':['standalone']}
    for k in ('owner','foreign'):
        providers=call(NATIVE,'GET','/api/v2/connection-providers',result[k]['token'],native=True)
        matches=[v for v in providers['items'] if v.get('id')==expected['id'] and v.get('version')==expected['version']]
        assert len(matches)==1 and all(matches[0][a]==b for a,b in expected.items())
    call(NATIVE,'GET','/api/v2/connection-providers',expect=401,native=True)
    print('PASS actual native owner and foreign tenant catalog readback of shared official standalone provider schema/version; unauthenticated denied')

if __name__=='__main__':
    from preflight import runtime_guard
    runtime_guard()
    folder=pathlib.Path(os.environ['TP819_LAB_PRIVATE_DIR'])/'private-role'
    {'setup':setup,'native':native}[sys.argv[1]](folder)
