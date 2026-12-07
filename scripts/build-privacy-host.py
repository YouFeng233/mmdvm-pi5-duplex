#!/usr/bin/env python3
"""Build a separate, explicitly experimental privacy Host from fixed source."""
import argparse,hashlib,json,platform,shlex,shutil,subprocess,tarfile,tempfile
from pathlib import Path
P=Path(__file__).resolve().parents[1]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source-bundle',type=Path,required=True);p.add_argument('--gateway-binaries',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--jobs',type=int,default=4);p.add_argument('--generate-patch-only',action='store_true');a=p.parse_args()
a.output.mkdir(parents=True,exist_ok=True)
assert {x.name for x in Path('/sys/class/net').iterdir()}=={'lo'},'Requires Docker --network none'
expected=json.loads((P/'vendor/radiofoundry-ambe/signalling-reference.json').read_text());lock=json.loads((P/'upstream.lock.json').read_text())
assert lock['host']['commit']==expected['host_commit']
archive=a.source_bundle/('host-'+expected['host_commit']+'.tar.gz')
assert sha(archive)==expected['host_archive_sha256'] and sha(P/'patches/host-dmr-only.patch')==expected['host_patch_sha256']
with tempfile.TemporaryDirectory() as temp:
 root=Path(temp)
 with tarfile.open(archive) as t:t.extractall(root,filter='data')
 host=next(x for x in root.iterdir() if x.is_dir())
 subprocess.run(['git','apply',str(P/'patches/host-dmr-only.patch')],cwd=host,check=True)
 patch=a.output/'host-rf-privacy-experimental.patch'
 subprocess.run(['python3',str(P/'scripts/prepare-privacy-host.py'),str(host),'--patch-output',str(patch)],check=True)
 if a.generate_patch_only:raise SystemExit(0)
 assert patch.read_bytes()==(P/'patches/host-rf-privacy-experimental.patch').read_bytes(),'Generated patch differs from reviewable patch'
 sources=[*sorted((P/'native/rf-privacy').glob('*.cpp')),*sorted((P/'native/rf-privacy').glob('*.hpp')),P/'vendor/radiofoundry-ambe/ambeFec.c',P/'vendor/radiofoundry-ambe/ambeFec.h']
 for path in sources:shutil.copyfile(path,host/path.name)
 (host/'GitVersion.h').write_text('const char* gitversion="'+expected['host_commit']+'";\n')
 subprocess.run(['gcc','-std=gnu99','-O2','-c','ambeFec.c','-o','PrivacyAmbeFec.o'],cwd=host,check=True)
 libs=subprocess.check_output(['pkg-config','--libs','libmosquitto'],text=True).strip()+' -lcrypto -lpthread -lutil PrivacyAmbeFec.o'
 flags='-O2 -g -Wall -std=c++17 -pthread -MMD -MD '+subprocess.check_output(['pkg-config','--cflags','libmosquitto'],text=True).strip()
 with (a.output/'host-build.log').open('w') as log:
  subprocess.run(['make','-j'+str(a.jobs),'CFLAGS='+flags,'LIBS='+libs],cwd=host,stdout=log,stderr=subprocess.STDOUT,check=True)
 shutil.copy2(host/'MMDVM-Host',a.output/'MMDVM-Host')
 old=json.loads((a.gateway_binaries/'build-result.json').read_text());gateway=old['projects']['gateway']
 assert gateway['commit']==lock['gateway']['commit'] and sha(a.gateway_binaries/'DMRGateway')==gateway['sha256']
 shutil.copy2(a.gateway_binaries/'DMRGateway',a.output/'DMRGateway')
 capabilities=json.loads(subprocess.check_output([str(a.output/'MMDVM-Host'),'--capabilities'],text=True));assert capabilities['rf_privacy_downlink'] and capabilities['experimental']
 result=dict(architecture=platform.machine(),experimental_rf_privacy=True,host_patch_sha256=expected['host_patch_sha256'],privacy_patch_sha256=sha(patch),native_sha256={str(path.relative_to(P)):sha(path) for path in sources},capabilities=capabilities,
  projects={'host':{**lock['host'],'version':subprocess.check_output([str(a.output/'MMDVM-Host'),'--version'],text=True).strip(),'sha256':sha(a.output/'MMDVM-Host')},'gateway':gateway})
 (a.output/'build-result.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
