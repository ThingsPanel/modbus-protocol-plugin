"""Disposable exact FC03/FC04 single or mixed synthetic fixture, no controls/write functions or external calls."""
import argparse,json,os,pathlib,re,socketserver,struct,threading
from preflight import EXPECTED
UNIT,ADDRESS,QUANTITY=7,10,1
def exact(sock,n):
 data=bytearray()
 while len(data)<n:
  b=sock.recv(n-len(data))
  if not b:
   if not data:raise EOFError()
   raise ValueError("partial frame")
  data.extend(b)
 return bytes(data)
class Fixture(socketserver.ThreadingTCPServer):
 allow_reuse_address=False
 daemon_threads=True
 def __init__(self,address=("127.0.0.1",0),private_dir=None,function=3):
  # Loopback is offline regression only. Fixed private address is the sole
  # future container mode; never bind wildcard, public or arbitrary host.
  if address!=("127.0.0.1",0) and address!=("172.31.219.80",15020):raise ValueError("unexpected fixture listen address")
  if function is not None and (type(function) is not int or function not in (3,4)):raise ValueError("unsupported fixture function")
  self.function=function;self.functions=(3,4) if function is None else (function,)
  self.lock=threading.Lock();self.data={"read_count":0,"reject_count":0,"value":123}
  if function is None:self.data={"read_count":0,"reject_count":0,"counts":{"3":0,"4":0},"values":{"3":123,"4":789}}
  self.private_dir=private_dir
  super().__init__(address,Handler)
  self._persist()
 def _persist(self):
  if self.private_dir:
   tmp=self.private_dir/".counters.tmp";final=self.private_dir/"counters.json"
   fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
   with os.fdopen(fd,"w") as f:json.dump(self.data,f);f.flush();os.fsync(f.fileno())
   os.replace(tmp,final)
 def sample(self,function):
  with self.lock:
   if self.private_dir:
    p=self.private_dir/"value.json"
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd) as f:value=json.load(f)
    if self.function is None:
     if not isinstance(value,dict) or set(value)!={"3","4"} or any(type(v) is not int or not 0<=v<=65535 for v in value.values()):raise ValueError("uint16 mixed fixture values")
     self.data["values"]=value
    else:
     if type(value) is not int or not 0<=value<=65535:raise ValueError("uint16 fixture value")
     self.data["value"]=value
   self.data["read_count"]+=1
   if self.function is None:
    self.data["counts"][str(function)]+=1;value=self.data["values"][str(function)]
   else:value=self.data["value"]
   self._persist();return value
 def set_offline_value(self,value):
  if self.private_dir is not None or self.function is None or type(value) is not int or not 0<=value<=65535:raise ValueError("offline-only uint16")
  with self.lock:self.data["value"]=value
 def set_offline_mixed(self,values):
  if self.private_dir is not None or self.function is not None or set(values)!={"3","4"} or any(type(v) is not int or not 0<=v<=65535 for v in values.values()):raise ValueError("offline-only mixed uint16")
  with self.lock:self.data["values"]=dict(values)
 def reject(self):
  with self.lock:self.data["reject_count"]+=1;self._persist()
class Handler(socketserver.BaseRequestHandler):
 def handle(self):
  self.request.settimeout(2)
  while True:
   try:
    header=exact(self.request,6)
   except (EOFError,TimeoutError):return
   except (OSError,ValueError):self.server.reject();return
   try:
    tx,proto,n=struct.unpack(">HHH",header)
    if proto!=0 or n!=6:raise ValueError("not exact MBAP")
    unit,function,address,quantity=struct.unpack(">BBHH",exact(self.request,6))
    if (unit,address,quantity)!=(UNIT,ADDRESS,QUANTITY) or function not in self.server.functions:raise ValueError("not exact fixture request")
    value=self.server.sample(function)
    self.request.sendall(struct.pack(">HHHBBBH",tx,0,5,UNIT,function,2,value))
   except (EOFError,OSError,ValueError):self.server.reject();return
def main():
 p=argparse.ArgumentParser();p.add_argument("--disposable-project");p.add_argument("--private-dir",type=pathlib.Path);g=p.add_mutually_exclusive_group(required=True);g.add_argument("--function",type=int,choices=(3,4));g.add_argument("--mixed",action="store_true");a=p.parse_args()
 # Future disposable container only; no published port. Owner orchestration
 # must independently fence network/peer; this CLI does not prove that fence.
 if not a.disposable_project or not re.fullmatch("tp819-ci-[0-9]+-[0-9]+",a.disposable_project) or os.environ.get("TP819_PROJECT")!=a.disposable_project:raise SystemExit("HOLD fixture requires dedicated reviewed project")
 if not a.private_dir or not a.private_dir.is_absolute() or a.private_dir.is_symlink() or not a.private_dir.is_dir() or a.private_dir.stat().st_mode&0o077:raise SystemExit("HOLD fixture requires owner-only state directory")
 if not (a.private_dir/"value.json").is_file() or (a.private_dir/"value.json").is_symlink():raise SystemExit("HOLD fixture value absent")
 if (a.private_dir/"counters.json").exists():raise SystemExit("HOLD fixture must start fresh")
 with Fixture(("172.31.219.80",15020),a.private_dir,function=a.function) as fixture:fixture.serve_forever()
if __name__=="__main__":main()
