#!/usr/bin/env python3
"""Compare published/native key loading on special files in an isolated ARM64 container."""
import argparse,hashlib,json,os,platform,socket,subprocess,tarfile,tempfile,time
from datetime import datetime,timezone
from pathlib import Path
P=Path(__file__).resolve().parents[1]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--source-bundle',type=Path,required=True);p.add_argument('--baseline-project',type=Path,required=True)
p.add_argument('--output',type=Path,required=True);p.add_argument('--baseline-only',action='store_true');a=p.parse_args()
assert platform.machine()=='aarch64' and os.geteuid()==0
assert {n.name for n in Path('/sys/class/net').iterdir()}=={'lo'},'Requires --network none'
a.output.parent.mkdir(parents=True,exist_ok=True);assert not a.output.exists(),'Refusing existing report'
reference=json.loads((P/'vendor/radiofoundry-ambe/signalling-reference.json').read_text())
archive=a.source_bundle/('host-'+reference['host_commit']+'.tar.gz');assert sha(archive)==reference['host_archive_sha256']
published=json.loads((P/'docs/validation/preview-10/core-build.json').read_text())
baseline=a.baseline_project/'native/rf-privacy/QueueCipher.cpp'
assert sha(baseline)==published['native_sha256']['native/rf-privacy/QueueCipher.cpp']
for header in ('QueueCipher.hpp','PrivacySignalling.hpp','MiAllocator.hpp','BurstCipher.hpp'):
 assert (P/'native/rf-privacy'/header).read_bytes()==(a.baseline_project/'native/rf-privacy'/header).read_bytes()
with tempfile.TemporaryDirectory() as directory:
 root=Path(directory)
 with tarfile.open(archive) as source:source.extractall(root,filter='data')
 host=next(n for n in root.iterdir() if n.is_dir())
 assert sha(P/'patches/host-dmr-only.patch')==reference['host_patch_sha256']
 subprocess.run(['git','apply',str(P/'patches/host-dmr-only.patch')],cwd=host,check=True)
 def compile_loader(source,name):
  binary=root/name
  subprocess.run(['g++','-std=c++17','-O2','-ffunction-sections','-fdata-sections','-I'+str(host),'-I'+str(P/'native/rf-privacy'),str(P/'scripts/test-fixtures/privacy-key-loader.cpp'),str(source),'-Wl,--gc-sections','-lcrypto','-o',str(binary)],check=True)
  return binary
 def run(binary,sequence,timeout=3):
  args=[str(binary)]
  for required,path in sequence:args.extend((str(int(required)),str(path)))
  start=time.monotonic();result=subprocess.run(args,cwd=root,capture_output=True,text=True,timeout=timeout,check=True)
  rows=[tuple(map(int,line.split())) for line in result.stdout.splitlines()]
  assert len(rows)==len(sequence)
  return rows,round((time.monotonic()-start)*1000,3)
 key_bytes=b'DMRAES1\n'+b'\xff'+bytes(range(32))
 key=root/'valid.key';key.write_bytes(key_bytes);key.chmod(0o600)
 fifo=root/'no-writer.fifo';os.mkfifo(fifo,0o600)
 old=compile_loader(baseline,'published-loader')
 value,valid_ms=run(old,[(True,key)]);assert value==[(1,1)]
 value,disabled_ms=run(old,[(False,fifo)]);assert value==[(0,0)]
 started=time.monotonic()
 try:run(old,[(True,fifo)],timeout=2)
 except subprocess.TimeoutExpired:baseline_fifo_blocked=True
 else:raise AssertionError('Published source unexpectedly did not reproduce FIFO blocking')
 results={'published_regular_key_valid':True,'published_regular_key_ms':valid_ms,'published_disabled_fifo_skipped':True,'published_disabled_fifo_ms':disabled_ms,'published_enabled_fifo_timeout_seconds':round(time.monotonic()-started,3),'published_fifo_block_reproduced':baseline_fifo_blocked}
 if not a.baseline_only:
  current=compile_loader(P/'native/rf-privacy/QueueCipher.cpp','fixed-loader')
  cases=[]
  def check(name,path,available=False,required=True):
   rows,elapsed=run(current,[(required,path)]);assert rows==[(int(required),int(available))],(name,rows)
   cases.append({'case':name,'required':required,'available':available,'elapsed_ms':elapsed})
  check('regular-valid-id255',key,True)
  check('fifo-no-writer',fifo)
  writer=os.open(fifo,os.O_RDWR|os.O_NONBLOCK)
  try:check('fifo-writer-present',fifo)
  finally:os.close(writer)
  check('disabled-fifo-not-read',fifo,required=False)
  check('directory',root)
  check('missing',root/'missing')
  check('relative-path',Path(key.name))
  linked=root/'linked';linked.symlink_to(key);check('symlink-to-valid-key',linked)
  dangling=root/'dangling';dangling.symlink_to(root/'missing');check('dangling-symlink',dangling)
  pipe_link=root/'fifo-link';pipe_link.symlink_to(fifo);check('symlink-to-fifo',pipe_link)
  hard=root/'hard-key';hard.write_bytes(key_bytes);hard.chmod(0o600);alias=root/'hard-alias';os.link(hard,alias)
  check('hard-linked-original',hard);check('hard-linked-alias',alias)
  for name,data,mode in [('empty',b'',0o600),('short',key_bytes[:-1],0o600),('long',key_bytes+b'!',0o600),('wrong-magic',b'BADKEY00'+key_bytes[8:],0o600),('world-readable',key_bytes,0o644),('no-permissions',key_bytes,0o000)]:
   path=root/name;path.write_bytes(data);path.chmod(mode);check(name,path)
  wrong=root/'wrong-owner';wrong.write_bytes(key_bytes);wrong.chmod(0o600);os.chown(wrong,65534,65534);check('wrong-owner',wrong)
  sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);sock.bind(str(root/'socket'))
  try:check('unix-socket',root/'socket')
  finally:sock.close()
  sequence=[(True,key),(True,fifo),(True,root/'missing'),(True,key),(False,fifo)]
  rows,elapsed=run(current,sequence);assert rows==[(1,1),(1,0),(1,0),(1,1),(0,0)]
  results.update(fixed_cases=cases,reconfigure_valid_invalid_valid_and_disable=True,reconfigure_elapsed_ms=elapsed)
 report={'passed':True,'fix_validated':not a.baseline_only,'checked_utc':datetime.now(timezone.utc).isoformat(),'architecture':platform.machine(),'baseline_key_reader_sha256':sha(baseline),'baseline_matches_published_native_source':True,'current_key_reader_sha256':sha(P/'native/rf-privacy/QueueCipher.cpp'),'source_sha256':{str(path.relative_to(P)):sha(path) for path in (Path(__file__),P/'scripts/test-fixtures/privacy-key-loader.cpp',P/'native/rf-privacy/QueueCipher.hpp')},'checks':results,'scope':'Actual QueueCipher configure/available API with pinned Host headers; unused voice sections discarded by linker. No Host service, UART, real network or RF. Public test key only.'}
 a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'passed':True,'fix_validated':report['fix_validated'],'baseline_fifo_block_reproduced':True,'fixed_cases':len(results.get('fixed_cases',[]))}))
