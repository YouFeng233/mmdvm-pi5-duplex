#!/usr/bin/env python3
"""Build ARM64, test-only PTY/transaction hooks and serial frame codecs."""
import argparse,hashlib,json,subprocess,tarfile,tempfile
from pathlib import Path
P=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--source-bundle',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
a.output.mkdir(parents=True,exist_ok=True)
assert {x.name for x in Path('/sys/class/net').iterdir()}=={'lo'}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
reference=json.loads((P/'vendor/radiofoundry-ambe/signalling-reference.json').read_text())
archive=a.source_bundle/('host-'+reference['host_commit']+'.tar.gz');assert sha(archive)==reference['host_archive_sha256']
with tempfile.TemporaryDirectory() as directory:
 root=Path(directory)
 with tarfile.open(archive) as t:t.extractall(root,filter='data')
 host=next(x for x in root.iterdir() if x.is_dir());subprocess.run(['git','apply',str(P/'patches/host-dmr-only.patch')],cwd=host,check=True)
 includes=['-I'+str(host),'-I'+str(P/'native/rf-privacy'),'-I'+str(P/'vendor/radiofoundry-ambe')];objects=[]
 for n,name in enumerate(['DMRFullLC','DMRLC','DMRSlotType','DMRCSBK','BPTC19696','Hamming','RS129','Golay2087','CRC','Sync','Utils','DMREMB','DMREmbeddedData','QR1676']):
  obj=root/(str(n)+'.o');objects.append(str(obj));subprocess.run(['g++','-std=c++17','-O0',*includes,'-c',str(host/(name+'.cpp')),'-o',str(obj)],check=True)
 fec=root/'fec.o';subprocess.run(['gcc','-O2','-c',str(P/'vendor/radiofoundry-ambe/ambeFec.c'),'-o',str(fec)],check=True)
 subprocess.run(['g++','-std=c++17','-O0',*includes,str(P/'scripts/test-fixtures/dmr-frame-encoder.cpp'),*objects,'-o',str(a.output/'encoder')],check=True)
 subprocess.run(['g++','-std=c++17','-O0',*includes,str(P/'scripts/test-fixtures/privacy-wire-inspector.cpp'),str(P/'native/rf-privacy/BurstCipher.cpp'),str(fec),*objects,'-lcrypto','-o',str(a.output/'inspector')],check=True)
 for source,name in [('pty-modem-lines.c','pty-modem-lines.so'),('privacy-transaction-pause.c','privacy-transaction-pause.so')]:
  subprocess.run(['gcc','-shared','-fPIC',str(P/'scripts/test-fixtures'/source),'-ldl','-o',str(a.output/name)],check=True)
files=['encoder','inspector','pty-modem-lines.so','privacy-transaction-pause.so']
sources=[Path(__file__),P/'scripts/test-fixtures/dmr-frame-encoder.cpp',P/'scripts/test-fixtures/privacy-wire-inspector.cpp',P/'scripts/test-fixtures/pty-modem-lines.c',P/'scripts/test-fixtures/privacy-transaction-pause.c',P/'native/rf-privacy/BurstCipher.cpp',P/'vendor/radiofoundry-ambe/ambeFec.c']
report={'binary_sha256':{name:sha(a.output/name) for name in files},'source_sha256':{p.relative_to(P).as_posix():sha(p) for p in sources},'test_only':True}
(a.output/'manifest.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({'built':files,'test_only':True}))
