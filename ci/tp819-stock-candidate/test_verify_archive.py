import copy,hashlib,io,json,pathlib,tarfile,tempfile,unittest
import verify_archive as v
def raw(x):return json.dumps(x,separators=(',',':')).encode()
def desc(b,media):return {'mediaType':media,'digest':'sha256:'+hashlib.sha256(b).hexdigest(),'size':len(b)}
def make_case(root,arch='amd64',wrong_config=False,bad_blob=False,duplicate=False,old_version=False):
    tag='thingspanel/modbus-managed:'+('1.0.3' if old_version else v.VERSION)+'-tp819-ci-123-1-'+arch
    runtime={'User':'65534:65534','Entrypoint':['/app/tp-plugin-modbus']}
    cfg=raw({'os':'linux','architecture':'arm64' if wrong_config and arch=='amd64' else arch,'config':runtime})
    c=desc(cfg,'application/vnd.oci.image.config.v1+json')
    layer=b'synthetic fixture not a production executable';l=desc(layer,'application/vnd.oci.image.layer.v1.tar')
    m=raw({'schemaVersion':2,'config':c,'layers':[l]});md=desc(m,'application/vnd.oci.image.manifest.v1+json');md['platform']={'os':'linux','architecture':arch}
    members={'index.json':raw({'schemaVersion':2,'manifests':[md]}),'manifest.json':raw([{'Config':'blobs/sha256/'+c['digest'][7:],'Layers':['blobs/sha256/'+l['digest'][7:]],'RepoTags':[tag]}]),'blobs/sha256/'+c['digest'][7:]:cfg,'blobs/sha256/'+l['digest'][7:]:layer+(b'x' if bad_blob else b''),'blobs/sha256/'+md['digest'][7:]:m}
    with tarfile.open(root/'archive.tar','w') as t:
        for name,data in list(members.items())+([('index.json',members['index.json'])] if duplicate else []):
            item=tarfile.TarInfo(name);item.size=len(data);t.addfile(item,io.BytesIO(data))
    (root/'inspect.json').write_text(json.dumps([{'Os':'linux','Architecture':arch,'Id':c['digest'],'Config':runtime}]))
    proof={'source_commit':v.SOURCE,'source_tree':v.TREE,'dockerfile_sha256':v.DOCKERFILE,'version':v.VERSION,'image_platform':'linux/'+arch,'tag':tag,'resolved_base_images':{'golang:1.26-alpine':'sha256:'+'a'*64,'alpine:3.23':'sha256:'+'b'*64},'binary_sha256':'c'*64}
    (root/'build.json').write_text(json.dumps(proof))
    return (root/'inspect.json',root/'archive.tar',tag,root/'receipt.json',arch,root/'build.json')
class Tests(unittest.TestCase):
    def fixture(self,**kwargs):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);return make_case(pathlib.Path(t.name),**kwargs)
    def test_both_architectures(self):
        for a in ('amd64','arm64'):
            with self.subTest(a=a):
                x=self.fixture(arch=a);v.verify(*x);r=json.loads(x[3].read_text());self.assertEqual(r['source_commit'],v.SOURCE);self.assertEqual(r['image_platform'],'linux/'+a)
    def test_old_private_version_rejected(self):
        with self.assertRaises(ValueError):v.verify(*self.fixture(old_version=True))
    def test_wrong_oci_config_arch(self):
        with self.assertRaises(ValueError):v.verify(*self.fixture(wrong_config=True))
    def test_corrupt_blob_rejected(self):
        with self.assertRaises(ValueError):v.verify(*self.fixture(bad_blob=True))
    def test_duplicate_entries_rejected(self):
        with self.assertRaises(ValueError):v.verify(*self.fixture(duplicate=True))
    def test_wrong_source_tree_rejected(self):
        x=self.fixture();p=json.loads(x[5].read_text());p['source_tree']='0'*40;x[5].write_text(json.dumps(p))
        with self.assertRaises(ValueError):v.verify(*x)
    def test_missing_base_resolution_rejected(self):
        x=self.fixture();p=json.loads(x[5].read_text());p['resolved_base_images']={};x[5].write_text(json.dumps(p))
        with self.assertRaises(ValueError):v.verify(*x)
if __name__=='__main__':unittest.main()
