"""Original stock updater/trust, no image rebuild; predecessor is historical release only."""
import hashlib,json,pathlib,re,shutil,subprocess,sys
HERE=pathlib.Path(__file__).resolve().parent
OLD=json.loads((HERE/'predecessor-pins.json').read_text())
NEW=json.loads((HERE/'public-v113-pins.json').read_text())
TRUST='2e6b4e5f748a6145ebadf228471da257c578cff498fb0a6ea7b899eed1aeb7f3'
AGENT='baf9c6f92c012e97fe4797d029ffd16b3484ccbbcb097ff580699ccd08473656'
IMAGE='sha256:8dca311079cbb0ac7f51e7aef2f847ff6cfc3f45612f2f5a282dfc99705da5ad'
ARCHIVE='12cef946564d5522f623a2fa3204dd44750a4f8d811c1585719f7e8a01aec7bc'
BINARY='b0933cb5f738947baca6b6c260f138eefa905ece2e81d7a0caccfa0c368c6496'
CHANGES=dict(version='1.0.4',source_commit='105d44d8ff61e77c9dac24293d8685eef4713d48',installer_commit='037dc1d01694783576a6572280736a0bc8cf1de0',image_id=IMAGE,image_archive_sha256=ARCHIVE,image_archive_size=22050816)
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(65536),b''):h.update(chunk)
    return h.hexdigest()
def canonical(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def require_live():
    assert NEW['state']=='VERIFIED_PUBLIC_DEFAULT' and type(NEW['release_id']) is int and NEW['release_id']==501755422
    assert re.fullmatch('[0-9a-f]{40}',NEW['default_main'])
    for k in ('catalog_sha256','signature_sha256'):assert re.fullmatch('[0-9a-f]{64}',NEW[k])
def checked_catalog(c,old=False):
    assert (c['release_tag'],c['version'],c['target_platform'],c.get('image_store','classic'),c['agent_sha256'])==(('plugin-connectors-v1.0.12','1.6.8','linux/amd64','classic',AGENT) if old else ('plugin-connectors-v1.0.13','1.6.9','linux/amd64','classic',AGENT))
    assert [x['id'] for x in c['plugins']]==OLD['ids'] and len(set(OLD['ids']))==97
    assert canonical([x for x in c['plugins'] if x['id']!='modbus'])==OLD['retained_sha256']
    e=next(x for x in c['plugins'] if x['id']=='modbus')
    assert e==(OLD['entry'] if old else dict(OLD['entry'],**CHANGES))
    assert e.get('delivery','preload')=='preload'
    return True
def verify_bundle(bundle,c,old):
    checked_catalog(c,old)
    p=OLD if old else NEW
    assert sha(bundle/'plugins/plugin-catalog.json')==p['catalog_sha256']
    assert sha(bundle/'plugins/plugin-catalog.json.sig')==p['signature_sha256']
    e=next(x for x in c['plugins'] if x['id']=='modbus')
    arc=bundle/'plugins/modbus-image.tar'
    assert sha(arc)==e['image_archive_sha256'] and arc.stat().st_size==(22018560 if old else 22050816)
def old_url(url):
    base='https://github.com/ThingsPanel/thingspanel-installer/releases/download/plugin-connectors-v1.0.12/'
    pages='https://install.thingspanel.io/plugins/connectors/'
    for n in ('catalog-linux-amd64.json','catalog-linux-amd64.json.sig'):
        if url==pages+n:return base+n
    assert url.startswith(base) and re.fullmatch(r'[a-z0-9-]+(?:\.tar)?',url[len(base):])
    return url
def activate(old=False):
    require_live()
    root=pathlib.Path.cwd();sys.path.insert(0,str(root/'config/native'))
    import update
    trust=update.plugin_trust_root(root);assert sha(trust)==TRUST
    assert subprocess.check_output(['docker','info','--format','{{.OSType}}/{{.Architecture}}'],text=True).strip() in ('linux/x86_64','linux/amd64')
    assert ['driver-type','io.containerd.snapshotter.v1'] not in (json.loads(subprocess.check_output(['docker','info','--format','{{json .DriverStatus}}'])) or [])
    image=OLD['entry']['image_id'] if old else IMAGE
    assert subprocess.run(['docker','image','inspect',image],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode!=0
    if old:
        assert update.active_plugin_directory(root) is None
        helpers=update.load_plugin_helpers(root)
        def fetch(url,destination,max_bytes):
            return helpers._download_stream(old_url(url),destination,max_bytes)
        stage=helpers.stage_plugin_bundle('linux/amd64',trust_root=trust,stage_parent=update.plugin_bundle_parent(root),containerd=False,connectors=True,downloader=fetch,accept_catalog=lambda c:checked_catalog(c,True))
        bundle=helpers.arrange_staged_bundle(stage)
        for name,digest in update.PLUGIN_HELPER_PROFILES[0].items():
            dest=bundle/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,dest);assert sha(dest)==digest
        c=update.load_plugin_helpers(bundle).verify_active_bundle(bundle,trust,'linux/amd64',require_unexpired=True)
        verify_bundle(bundle,c,True);update.record_pending_plugin(root,bundle)
        managed=(bundle,trust,c,True)
    else:
        # Stock updater's default Pages URL and pinned original trust: no overrides.
        managed=update.prepare_optional_plugin(root,allow_download=True)
        assert managed is not None and managed[3] is True
        bundle,t,c,_=managed;assert t==trust;verify_bundle(bundle,c,False)
    assert update.preload_plugin_images(bundle,c)
    assert subprocess.check_output(['docker','image','inspect',image,'--format','{{.Id}} {{.Os}}/{{.Architecture}}'],text=True).strip()==image+' linux/amd64'
    assert update.activate_plugin_agent(root,None,managed,False)
    assert update.active_plugin_directory(root)==bundle and update.pending_plugin_directory(root) is None
    print('PASS '+('historical-v112-signed-preload' if old else 'official-default-v113-signed-preload'),flush=True)
if __name__=='__main__':
    assert sys.argv[1] in ('fresh','reapply')
    activate(old=sys.argv[1]=='reapply')
