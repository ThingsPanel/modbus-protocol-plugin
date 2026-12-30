"""Private runner package checks. No publication, no external network or signing."""
import gzip,hashlib,io,json,pathlib,re,shutil,sys,tarfile
P=pathlib.Path
def require(v,label):
    if not v:raise ValueError(label)
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(p.read_text())
def write(p,obj):p.write_text(json.dumps(obj,indent=2,sort_keys=True)+'\n')
def safe_name(n):
    q=P(n);return not q.is_absolute() and '..' not in q.parts and str(q)==n
def tree(p):
    out={}
    for f in sorted(p.rglob('*')):
        require(not f.is_symlink(),'unexpected symlink')
        if f.is_file():out[f.relative_to(p).as_posix()]=digest(f)
    return out
def source(pins,work):
    s=work/'corresponding-source'; modules={}
    for line in (work/'modules.txt').read_text().splitlines():
        name,path=line.split('|',1)
        require(name not in modules,'module duplicate');modules[name]=P(path)
    require(set(modules)==set(pins['module_names']) and sorted((work/'linked.txt').read_text().splitlines())==sorted(pins['module_names']),'compiled dependency closure mismatch')
    require(not any('go-basic/uuid' in name for name in modules),'UUID dep linked')
    for name,rows in pins['notice_manifest'].items():
        root=modules[name]
        require(root.is_dir() and (root.resolve().is_relative_to(work.resolve())),'module source outside private work')
        dest=s/'notices'/name;dest.mkdir(parents=True,exist_ok=True)
        for filename,h in rows.items():
            require(safe_name(filename) and '/' not in filename,'notice path')
            f=root/filename
            require(f.is_file() and not f.is_symlink() and digest(f)==h,'exact module notice hash')
            shutil.copyfile(f,dest/filename);(dest/filename).chmod(0o644)
    write(s/'notices/notice-manifest.json',pins['notice_manifest'])
    require(len(modules)==24 and sum(len(x) for x in pins['notice_manifest'].values())==32,'source notice count')
    print('PASS private source closure 24 linked modules including own / 32 original notices; unlicensed UUID absent')
def bases(pins,work):
    for name in ('go','alpine'):
        x,=read(work/f'{name}-base-inspect.json')
        require(x['Id']==pins[f'{name}_config'] and x['Os']=='linux' and x['Architecture']=='amd64','actual official base config/arch')
        require(any(v.endswith('@'+pins[f'{name}_index']) for v in x.get('RepoDigests',[])),'official base index identity')
    apk=work/'corresponding-source/runtime-apks'/pins['ca_apk_name']
    require(apk.stat().st_size==pins['ca_apk_size'] and digest(apk)==pins['ca_apk_sha256'],'official CA package bytes')
    print('PASS actual official native base image IDs and pinned CA APK')
def archive(raw,out,tag,base_diffs):
    with tarfile.open(raw,'r:') as t:
        members={}
        for m in t:
            if m.isdir():
                require(m.name in ('blobs','blobs/sha256'),'archive directory')
                continue
            require(m.isfile() and m.name not in members and re.fullmatch(r'index.json|manifest.json|oci-layout|repositories|blobs/sha256/[0-9a-f]{64}',m.name),'unsafe archive member')
            members[m.name]=m
        def get(n):
            require(n in members,'missing archive member')
            return t.extractfile(members[n]).read()
        def blob(d):
            k='blobs/sha256/'+d['digest'].removeprefix('sha256:');b=get(k)
            require(len(b)==d['size'] and 'sha256:'+sha(b)==d['digest'],'OCI blob/hash')
            return k,b
        require(json.loads(get('oci-layout'))=={'imageLayoutVersion':'1.0.0'},'bad OCI layout')
        desc,=json.loads(get('index.json'))['manifests']
        require(desc['mediaType'] in ('application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.v2+json'),'OCI single manifest')
        _,mb=blob(desc);mf=json.loads(mb);ck,cb=blob(mf['config']);cfg=json.loads(cb)
        require(cfg['os']=='linux' and cfg['architecture']=='amd64','native image architecture')
        c=cfg['config'];require(c['User']=='65534:65534' and c['Entrypoint']==['/app/tp-plugin-modbus'] and not any(c.get(k) for k in ('Labels','Volumes','OnBuild','Cmd')),'unsafe image metadata')
        require(c['WorkingDir']=='/app' and set(c['ExposedPorts'])=={'1502/tcp','1503/tcp'},'managed image contract')
        docker,=json.loads(get('manifest.json'))
        require(docker['RepoTags']==[tag] and docker['Config']==ck,'legacy Docker config/tag')
        layerkeys=[];diffs=cfg['rootfs']['diff_ids']
        require(diffs[:len(base_diffs)]==base_diffs and len(diffs)==len(mf['layers']) and len(diffs)>len(base_diffs),'base/diffIDs')
        for layer,diff in zip(mf['layers'],diffs):
            k,b=blob(layer);layerkeys.append(k)
            mt=layer['mediaType']
            if mt.endswith(('+gzip','gzip')):b=gzip.decompress(b)
            else:require(mt.endswith('.tar'),'unexpected layer compression')
            require('sha256:'+sha(b)==diff,'rootfs diff ID')
        require(layerkeys==docker['Layers'],'Docker/OCI layers differ')
        if 'repositories' in members:
            repo,local=tag.rsplit(':',1)
            require(json.loads(get('repositories'))=={repo:{local:layerkeys[-1].rsplit('/',1)[1]}},'legacy repositories mismatch')
        # Validate every raw content-addressed blob, including unreferenced blobs.
        with tarfile.open(out,'w',format=tarfile.USTAR_FORMAT) as dst:
            for n in members:
                b=get(n)
                if n.startswith('blobs/'):require(sha(b)==n.rsplit('/',1)[1],'unreferenced blob hash')
                if n=='repositories':continue
                m=tarfile.TarInfo(n);m.size=len(b);m.mode=0o644;m.uid=m.gid=m.mtime=0;dst.addfile(m,io.BytesIO(b))
        return {'image_id':mf['config']['digest'],'manifest_id':desc['digest'],'rootfs_diff_ids':diffs}
def image(pins,work,tag):
    s=work/'corresponding-source';r=work/'readback'
    expected={f'{n}/{f}':h for n,rows in pins['notice_manifest'].items() for f,h in rows.items()}
    require(tree(r/'licenses/modules')=={**expected,'notice-manifest.json':digest(s/'notices/notice-manifest.json')},'actual runtime module notices differ')
    require(tree(r/'licenses/go-toolchain')==pins['toolchain_notices'],'actual runtime Go notices differ')
    require((r/'licenses/go-version.txt').read_text().strip()==pins['go_version'],'Go toolchain version')
    require('ca-certificates-20261020-r0' in (r/'licenses/alpine-package-inventory.txt').read_text(),'runtime CA inventory')
    for f in ('form_config.json','form_voucher.json','form_voucher_type.json'):
        require(digest(r/'app'/f)==digest(s/'modbus'/f),'managed form bytes')
    require(digest(r/'app/config.yaml')==digest(s/'modbus/configs/managed.yaml'),'managed config bytes')
    b=(r/'app/tp-plugin-modbus').read_bytes();require(b[:6]==b'\x7fELF\x02\x01' and int.from_bytes(b[18:20],'little')==62,'native x64 ELF')
    bi=(work/'go-build-info.txt').read_text()
    require('go-basic/uuid' not in bi and 'github.com/ThingsPanel/tp-protocol-sdk-go\tv1.1.8' in bi and '=>\t../sdk\t(devel)' in bi,'actual SDK linked private replacement')
    x,=read(work/'image-inspect.json');base,=read(work/'alpine-base-inspect.json')
    out=work/'private-managed-amd64.tar'
    meta=archive(work/'raw-image.tar',out,tag,base['RootFS']['Layers'])
    require(x['Id']==meta['image_id'] and x['RootFS']['Layers']==meta['rootfs_diff_ids'] and x['Config']['User']=='65534:65534','actual loaded image/config mismatch')
    meta.update(image_archive_sha256=digest(out),image_archive_size=out.stat().st_size,app_sha256=sha(b),source_manifest=tree(s))
    write(work/'private-image-proof.json',meta)
    print('PASS private actual OCI/Docker archive, app and 32+11 original notices')
def result(pins,work,tag,result_path):
    x,=read(work/'reloaded-image.json');m=read(work/'private-image-proof.json')
    require(x['Id']==m['image_id'] and x['RootFS']['Layers']==m['rootfs_diff_ids'],'reloaded private package identity')
    archive_path=work/'private-managed-amd64.tar'
    require(digest(archive_path)==m['image_archive_sha256'],'reloaded archive drift')
    out={k:pins[k] for k in ('source_commit','source_tree','sdk_commit','sdk_tree','fixture_semver')}
    out.update({k:m[k] for k in ('image_id','manifest_id','image_archive_sha256','image_archive_size','app_sha256')})
    out.update(local_provider_artifact_digest='sha256:'+m['image_archive_sha256'],tag=tag,image_platform='linux/amd64',archive_path=str(archive_path),source_path=str(work/'corresponding-source'),status='private synthetic fixture only; unpublished SDK source replacement; no release or distribution')
    require(not result_path.exists(),'result already exists')
    write(result_path,out);result_path.chmod(0o600)
    print('PASS PRIVATE_LOCAL_BUILD image='+out['image_id']+' archive_sha256='+out['image_archive_sha256']+' app_sha256='+out['app_sha256']+' user=65534:65534; no image/artifact upload')
if __name__=='__main__':
    try:
        mode=sys.argv[1];pins=read(P(sys.argv[2]));work=P(sys.argv[3])
        if mode=='source':source(pins,work)
        elif mode=='bases':bases(pins,work)
        elif mode=='image':image(pins,work,sys.argv[4])
        elif mode=='result':result(pins,work,sys.argv[4],P(sys.argv[5]))
        else:raise ValueError('mode')
    except Exception:
        print('FAIL PRIVATE BUILD '+(sys.argv[1] if len(sys.argv)>1 and sys.argv[1] in ('source','bases','image','result') else 'preflight'))
        raise SystemExit(1) from None
