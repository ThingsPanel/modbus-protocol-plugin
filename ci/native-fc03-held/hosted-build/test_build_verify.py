"""Synthetic structural unit tests only. No Docker/network and no deployed fixture."""
import importlib.util,io,json,pathlib,tarfile,tempfile,unittest
P=pathlib.Path
spec=importlib.util.spec_from_file_location('build_verify',P(__file__).parent/'build-verify.py')
v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v)
import hashlib
def raw_sha(b):return 'sha256:'+hashlib.sha256(b).hexdigest()
def compact(x):return json.dumps(x,separators=(',',':')).encode()
def synthetic(tarpath,tag='private-modbus:unit',arch='amd64',bad_layer=False):
    # Purely synthetic content, not a valid released or runnable image.
    layer=b'synthetic layer bytes';h=raw_sha(layer)
    cfg={'architecture':arch,'os':'linux','rootfs':{'diff_ids':[h]},'config':{'User':'65534:65534','Entrypoint':['/app/tp-plugin-modbus'],'WorkingDir':'/app','ExposedPorts':{'1502/tcp':{},'1503/tcp':{}}}}
    cb=compact(cfg);ch=raw_sha(cb)
    mf={'config':{'digest':ch,'size':len(cb)},'layers':[{'mediaType':'application/vnd.oci.image.layer.v1.tar','digest':h,'size':len(layer)}]}
    mb=compact(mf);mh=raw_sha(mb)
    blob=lambda h:'blobs/sha256/'+h[7:]
    names={'oci-layout':compact({'imageLayoutVersion':'1.0.0'}),'index.json':compact({'manifests':[{'mediaType':'application/vnd.oci.image.manifest.v1+json','digest':mh,'size':len(mb)}]}),'manifest.json':compact([{'RepoTags':[tag],'Config':blob(ch),'Layers':[blob(h)]}]),'repositories':compact({tag.split(':')[0]:{tag.split(':')[1]:h[7:]}}),blob(h):layer if not bad_layer else layer[:-1]+b'X',blob(ch):cb,blob(mh):mb}
    with tarfile.open(tarpath,'w') as t:
        for n,b in names.items():
            m=tarfile.TarInfo(n);m.size=len(b);t.addfile(m,io.BytesIO(b))
    return ch,mh
class ArchiveTests(unittest.TestCase):
    def test_synthetic_shape_only(self):
        with tempfile.TemporaryDirectory() as d:
            p=P(d);ch,mh=synthetic(p/'raw.tar')
            result=v.archive(p/'raw.tar',p/'normalized.tar','private-modbus:unit',[])
            self.assertEqual((result['image_id'],result['manifest_id']),(ch,mh))
            with tarfile.open(p/'normalized.tar') as t:self.assertNotIn('repositories',t.getnames())
    def test_tampered_layer_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=P(d);synthetic(p/'raw.tar',bad_layer=True)
            with self.assertRaises(ValueError):v.archive(p/'raw.tar',p/'normalized.tar','private-modbus:unit',[])
    def test_wrong_arch_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=P(d);synthetic(p/'raw.tar',arch='arm64')
            with self.assertRaises(ValueError):v.archive(p/'raw.tar',p/'normalized.tar','private-modbus:unit',[])
    def test_wrong_tag_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=P(d);synthetic(p/'raw.tar')
            with self.assertRaises(ValueError):v.archive(p/'raw.tar',p/'normalized.tar','private-modbus:other',[])
if __name__=='__main__':unittest.main()
