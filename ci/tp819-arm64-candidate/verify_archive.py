"""Verify local official-compatible managed ARM64 candidate archive; no signing or publication."""
import hashlib
import json
import pathlib
import re
import sys
import tarfile

SOURCE='2560f280092d5331394ffb235a2736a0e50304d2'
MAX=512<<20

def require(ok,reason):
    if not ok:raise ValueError(reason)

def sha_file(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def validate_runtime(config):
    require(config.get('User')=='65534:65534','expected nonroot')
    require(config.get('Entrypoint')==['/app/tp-plugin-modbus'],'unexpected entrypoint')
    require(not any(config.get(k) for k in ('Labels','Volumes','OnBuild','Cmd')),'unexpected image defaults')

def verify(inspect,archive,tag,receipt):
    require(re.fullmatch(r'thingspanel/modbus-managed:1\.0\.3-tp819-ci-[1-9][0-9]*-[1-9][0-9]*-arm64',tag) is not None,'unexpected test-only tag')
    image,=json.loads(inspect.read_text())
    require(image['Os']=='linux' and image['Architecture']=='arm64','Docker image architecture')
    validate_runtime(image['Config'])
    require(re.fullmatch(r'sha256:[0-9a-f]{64}',image['Id']) is not None,'invalid config digest')
    require(archive.is_file() and not archive.is_symlink() and 0<archive.stat().st_size<=MAX,'archive size/type')
    with tarfile.open(archive) as t:
        members=t.getmembers()
        names=[m.name for m in members]
        require(len(names)==len(set(names)),'duplicate archive paths')
        by_name={m.name:m for m in members}
        def read(name,max_size=MAX):
            member=by_name[name]
            require(member.isfile() and 0<member.size<=max_size,'unexpected archive file size/type')
            with t.extractfile(member) as f:
                data=f.read(max_size+1)
            require(len(data)==member.size,'truncated archive content')
            return data
        def blob(d,max_size=MAX):
            digest=d['digest'];size=d['size']
            require(re.fullmatch(r'sha256:[0-9a-f]{64}',digest) is not None,'invalid descriptor digest')
            require(type(size) is int and 0<size<=max_size,'descriptor size')
            raw=read('blobs/sha256/'+digest[7:],max_size)
            require(len(raw)==size and hashlib.sha256(raw).hexdigest()==digest[7:],'blob digest/size mismatch')
            return raw
        index=json.loads(read('index.json',4<<20));require(index['schemaVersion']==2,'unsupported index')
        descriptor,=index['manifests']
        require(descriptor['mediaType'] in ('application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.v2+json'),'not image manifest')
        if 'platform' in descriptor:
            require(descriptor['platform']['os']=='linux' and descriptor['platform']['architecture']=='arm64','index platform')
        manifest=json.loads(blob(descriptor,4<<20));require(manifest['schemaVersion']==2,'manifest schema')
        require(manifest['config']['digest']==image['Id'],'manifest config != actual Docker image')
        config=json.loads(blob(manifest['config'],4<<20))
        require(config['os']=='linux' and config['architecture']=='arm64','OCI config platform')
        validate_runtime(config['config'])
        require(len(manifest['layers'])>0,'empty image layers')
        for layer in manifest['layers']:blob(layer)
        legacy,=json.loads(read('manifest.json',4<<20))
        require(legacy['Config']=='blobs/sha256/'+manifest['config']['digest'][7:],'classic config != OCI')
        require(legacy['Layers']==['blobs/sha256/'+x['digest'][7:] for x in manifest['layers']],'classic layers != OCI')
        require(legacy['RepoTags']==[tag],'classic tag mismatch')
    result={'source_commit':SOURCE,'version':'1.0.3','test_only':True,'image_platform':'linux/arm64','image_id':image['Id'],'manifest_id':descriptor['digest'],'tag':tag,'archive_sha256':sha_file(archive),'archive_size':archive.stat().st_size}
    receipt.write_text(json.dumps(result,indent=2)+'\n')
    print('PASS exact Linux ARM64 nonroot managed Docker config, OCI manifest and layers, classic manifest, archive digest')
if __name__=='__main__':
    verify(pathlib.Path(sys.argv[1]),pathlib.Path(sys.argv[2]),sys.argv[3],pathlib.Path(sys.argv[4]))
