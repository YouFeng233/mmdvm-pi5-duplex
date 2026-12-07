#!/usr/bin/env python3
"""Offline ARM64 Host-codec privacy signaling and component pipeline verification."""
import argparse,hashlib,json,platform,subprocess,tarfile,tempfile
from datetime import datetime,timezone
from pathlib import Path
P=Path(__file__).resolve().parents[1]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--source-bundle',type=Path,required=True);p.add_argument('--reference',type=Path,required=True)
p.add_argument('--signalling-reference',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
a.output.parent.mkdir(parents=True,exist_ok=True);a.output.unlink(missing_ok=True)
assert {x.name for x in Path('/sys/class/net').iterdir()}=={'lo'},'Requires Docker --network none'
old=json.loads((P/'vendor/radiofoundry-ambe/reference-manifest.json').read_text())
new=json.loads((P/'vendor/radiofoundry-ambe/signalling-reference.json').read_text())
lock=json.loads((P/'upstream.lock.json').read_text())
assert old['commit']==new['commit'] and lock['host']['commit']==new['host_commit']
for root,manifest in ((a.reference,old),(a.signalling_reference,new)):
 for name,digest in manifest['sha256'].items():assert sha(root/name)==digest,name
archive=a.source_bundle/('host-'+new['host_commit']+'.tar.gz')
assert sha(archive)==new['host_archive_sha256']
assert sha(P/'patches/host-dmr-only.patch')==new['host_patch_sha256']
with tempfile.TemporaryDirectory() as temp:
 root=Path(temp)
 with tarfile.open(archive) as t:t.extractall(root,filter='data')
 host=next(x for x in root.iterdir() if x.is_dir())
 subprocess.run(['git','apply',str(P/'patches/host-dmr-only.patch')],cwd=host,check=True)
 includes=['-I'+str(host),'-I'+str(P/'native/rf-privacy'),'-I'+str(P/'vendor/radiofoundry-ambe'),'-I'+str(a.signalling_reference/'core'),'-I'+str(a.reference/'core'),'-I'+str(a.reference/'hal')]
 objects=[]
 for i,name in enumerate(['DMRFullLC','DMRLC','DMRSlotType','BPTC19696','Hamming','RS129','Golay2087','CRC','Sync','Utils','DMREMB','DMREmbeddedData','QR1676']):
  obj=root/('host-'+str(i)+'.o');objects.append(str(obj))
  subprocess.run(['g++','-std=c++17','-O0',*includes,'-c',str(host/(name+'.cpp')),'-o',str(obj)],check=True)
 for i,path in enumerate([P/'vendor/radiofoundry-ambe/ambeFec.c',a.signalling_reference/'core/dmr/fec/dmrFec.c',a.signalling_reference/'core/dmr/call/dmr_lc.c']):
  obj=root/('reference-'+str(i)+'.o');objects.append(str(obj))
  subprocess.run(['gcc','-std=gnu99','-O2',*includes,'-c',str(path),'-o',str(obj)],check=True)
 binary=root/'signalling-test'
 sources=['native/rf-privacy/PrivacySignalling.cpp','native/rf-privacy/BurstCipher.cpp','native/rf-privacy/MiAllocator.cpp','scripts/test-fixtures/privacy-signalling-test.cpp']
 subprocess.run(['g++','-std=c++17','-O2','-Wall','-Wextra','-Werror','-UNDEBUG','-fsanitize=undefined','-fno-sanitize-recover=undefined',*includes,*[str(P/name) for name in sources],*objects,'-lcrypto','-o',str(binary)],check=True)
 result=json.loads(subprocess.check_output([str(binary),str(root/'mi-state')],text=True))
 assert result['passed']
 result.update(checked_utc=datetime.now(timezone.utc).isoformat(),architecture=platform.machine(),host_commit=new['host_commit'],reference_commit=new['commit'],
  undefined_behavior_sanitizer=True,undefined_behavior_sanitizer_scope='Project adapter, cipher, allocator and fixture; upstream Host/C reference objects not instrumented',
  source_sha256={name:sha(P/name) for name in sources+['native/rf-privacy/PrivacySignalling.hpp']},
  integrated_into_host_event_loop=False,physical_radio_accessed=False,
  scope='Actual locked Host codecs versus independent locked RadioFoundry CRC/RS/BPTC/slot/EMB/embedded-LC/Burst-F encoders, plus composed reservation/cipher/signalling calls. No live Host queue, admin configuration or handheld interoperability assertion.')
 a.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
