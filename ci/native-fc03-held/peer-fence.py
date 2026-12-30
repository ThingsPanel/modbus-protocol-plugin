"""Exact candidate-only forward peer allowlist; disposable official PR runner only."""
import ipaddress,json,os,pathlib,re,subprocess,sys
from preflight import runtime_guard,EXPECTED

NET_CIDR='172.31.219.0/24'
class FenceFailure(Exception):
    pass
def require(condition,label):
    if not condition:raise FenceFailure(label)
def read_json(run,label,*args):
    try:return json.loads(run(label,*args))
    except (ValueError,TypeError):raise FenceFailure(label) from None
def read_cmd(label,*args):
    try:return subprocess.check_output(args,text=True,stderr=subprocess.DEVNULL,timeout=30).strip()
    except (subprocess.SubprocessError,OSError):raise FenceFailure(label) from None
def call_cmd(label,*args):
    try:subprocess.run(args,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
    except (subprocess.SubprocessError,OSError):raise FenceFailure(label) from None
def ensure_bridge_filter(run,call):
    # Called only after root/ephemeral runner validation. Enabling bridge
    # netfilter tightens the existing external and future internal restriction.
    # Never proceed if the capability cannot be read back as exactly 1.
    try:v=run('bridge-filter-read','sysctl','-n','net.bridge.bridge-nf-call-iptables')
    except FenceFailure:
        call('bridge-filter-modprobe','modprobe','br_netfilter')
        v=run('bridge-filter-read','sysctl','-n','net.bridge.bridge-nf-call-iptables')
    if v=='0':
        call('bridge-filter-enable','sysctl','-w','net.bridge.bridge-nf-call-iptables=1')
    elif v!='1':
        raise FenceFailure('bridge-filter-read')
    require(run('bridge-filter-readback','sysctl','-n','net.bridge.bridge-nf-call-iptables')=='1','bridge-filter-readback')

def resolve_peers(run,project,state,pins):
    net=project+'_thingspanel_network'
    data=read_json(run,'network-inspect','docker','network','inspect',net)
    try:
        n=data[0]
        configs=n['IPAM']['Config']
        require(len(data)==1 and n['Name']==net and n['Driver']=='bridge' and len(configs)==1 and configs[0]['Subnet']==NET_CIDR and n.get('EnableIPv6') is False,'network-topology')
        netid=n['Id']
    except (KeyError,IndexError,TypeError):raise FenceFailure('network-topology') from None
    def inspect(cid, label):
        require(bool(re.fullmatch(r'[0-9a-f]{64}',cid)) or (label=='fixture-inspect' and cid==project+'-simulator'),label)
        d=read_json(run,label,'docker','inspect',cid)
        try:
            x=d[0]
            require(len(d)==1 and x['State']['Running'] and (x['Id']==cid if re.fullmatch(r'[0-9a-f]{64}',cid) else x['Name'].lstrip('/')==cid),label)
            return x
        except (KeyError,IndexError,TypeError):raise FenceFailure(label) from None
    def endpoint(x,label):
        try:
            e=x['NetworkSettings']['Networks'][net];ip=e['IPAddress']
            require(e['NetworkID']==netid and isinstance(ipaddress.ip_address(ip),ipaddress.IPv4Address) and ipaddress.ip_address(ip) in ipaddress.ip_network(NET_CIDR),label)
            return e,ip
        except (KeyError,TypeError,ValueError):raise FenceFailure(label) from None
    def service(name):
        # Compose returns a 64-character ID with --no-trunc; never assume a
        # truncated ID or service alias identifies the expected live container.
        label='compose-'+name
        cid=run(label,'docker','compose','ps','-q','--no-trunc',name)
        require(bool(re.fullmatch(r'[0-9a-f]{64}',cid)),label)
        x=inspect(cid,label)
        try:
            labels=x['Config']['Labels']
            require(labels['com.docker.compose.project']==project and labels['com.docker.compose.service']==name,label)
        except (KeyError,TypeError):raise FenceFailure(label) from None
        return cid,x
    candidate=inspect(state['cid'],'candidate-inspect')
    e,src=endpoint(candidate,'candidate-network')
    try:
        require(candidate['Image']==pins['image_id'],'candidate-image')
        require(candidate['Config']['User'] not in ('','0','0:0','root') and candidate['HostConfig']['ReadonlyRootfs'] and 'ALL' in candidate['HostConfig']['CapDrop'],'candidate-rootless')
    except (KeyError,TypeError):raise FenceFailure('candidate-rootless') from None
    _,backend=service('backend');e,bip=endpoint(backend,'backend-network')
    require('backend' in (e.get('Aliases') or []),'backend-alias')
    # Stock mosquitto shares broker-owner's network namespace. The owner is
    # the actual network endpoint with Compose alias mosquitto; never use
    # mosquitto's own NetworkSettings or address.
    owner_id,owner=service('broker-owner');e,mip=endpoint(owner,'broker-owner-network')
    require('mosquitto' in (e.get('Aliases') or []),'broker-owner-alias')
    _,broker=service('mosquitto')
    mode=broker.get('HostConfig',{}).get('NetworkMode')
    require(mode in {'container:'+owner_id,'container:'+owner['Name'].lstrip('/')},'mosquitto-namespace')
    _,encore=service('encore-api');e,eip=endpoint(encore,'encore-network')
    require('encore-api' in (e.get('Aliases') or []),'encore-alias')
    fixture=inspect(project+'-simulator','fixture-inspect');_,fip=endpoint(fixture,'fixture-network')
    require(fip==pins['fixture_ip'] and not fixture.get('HostConfig',{}).get('PortBindings'),'fixture-ip')
    peers=[(bip,9999),(eip,14000),(mip,1883),(fip,pins['fixture_port'])]
    require(len({ip for ip,_ in peers})==4 and src not in {ip for ip,_ in peers},'peer-uniqueness')
    return src,peers

def main():
    runtime_guard()
    root=pathlib.Path(os.environ['TP819_LAB_DIR'])
    p=dict(EXPECTED,**json.loads(pathlib.Path(os.environ['TP819_BUILD_RESULT']).read_text()))
    st=json.loads((pathlib.Path(os.environ['TP819_LAB_PRIVATE_DIR'])/'managed-state.json').read_text())
    proj=os.environ['TP819_PROJECT']
    ensure_bridge_filter(read_cmd,call_cmd)
    src,peers=resolve_peers(read_cmd,proj,st,p)
    tag=proj+'-modbus-peer';chain='MBR'+str(os.getpid())
    require(len(chain)<28,'iptables-chain-create')
    def ipt(label,*args):call_cmd(label,'iptables','--wait','10',*args)
    ipt('iptables-chain-create','-N',chain)
    # Journal immediately after creation for exact cleanup if later rules fail.
    try:(root.parent/'private/peer-fence.json').write_text(json.dumps({'source':src,'tag':tag,'chain':chain}))
    except OSError:raise FenceFailure('peer-journal') from None
    for ip,port in peers:ipt('iptables-rule-add','-A',chain,'-d',ip,'-p','tcp','--dport',str(port),'-j','ACCEPT')
    ipt('iptables-rule-add','-A',chain,'-d',NET_CIDR,'-m','conntrack','--ctstate','ESTABLISHED,RELATED','-j','ACCEPT')
    ipt('iptables-rule-add','-A',chain,'-j','REJECT')
    ipt('iptables-jump','-I','DOCKER-USER','-s',src,'-m','comment','--comment',tag,'-j',chain)
    ipt('iptables-readback','-C','DOCKER-USER','-s',src,'-m','comment','--comment',tag,'-j',chain)
    for ip,port in peers:ipt('iptables-readback','-C',chain,'-d',ip,'-p','tcp','--dport',str(port),'-j','ACCEPT')
    ipt('iptables-readback','-C',chain,'-d',NET_CIDR,'-m','conntrack','--ctstate','ESTABLISHED,RELATED','-j','ACCEPT')
    ipt('iptables-readback','-C',chain,'-j','REJECT')
    print('PASS exact candidate peer fence installed before owner access; rules present, actual wire evidence required')

if __name__=='__main__':
    try:main()
    except FenceFailure as e:
        print('FAIL PEER GATE '+str(e),flush=True);sys.exit(1)
    except (ValueError,KeyError,OSError,TypeError):
        print('FAIL PEER GATE preflight-input',flush=True);sys.exit(1)
    except Exception:
        print('FAIL PEER GATE unexpected',flush=True);sys.exit(1)
