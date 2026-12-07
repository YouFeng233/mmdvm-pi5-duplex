#!/usr/bin/env python3
"""Build/run the experimental voice primitive offline on ARM64; no radio access."""
import argparse,hashlib,json,platform,re,subprocess,tempfile
from datetime import datetime,timezone
from pathlib import Path
P=Path(__file__).resolve().parents[1]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--reference',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
a=p.parse_args();a.output.parent.mkdir(parents=True,exist_ok=True);a.output.unlink(missing_ok=True)
assert {x.name for x in Path('/sys/class/net').iterdir()}=={'lo'},'Requires Docker --network none'
vendor=P/'vendor/radiofoundry-ambe';provenance=json.loads((vendor/'provenance.json').read_text())
reference=json.loads((a.reference/'reference-manifest.json').read_text())
expected=json.loads((vendor/'reference-manifest.json').read_text())
assert reference==expected,'External reference manifest differs from the project pin'
assert reference['commit']==provenance['commit']=='a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783'
for name,digest in reference['sha256'].items():assert sha(a.reference/name)==digest,name
for name,digest in provenance['sha256'].items():assert sha(vendor/name)==digest,name
with tempfile.TemporaryDirectory() as directory:
 root=Path(directory)
 source=(a.reference/'tests/host/dmrAesTest.c').read_text()
 captures=re.findall(r'"([0-9a-f]{54})"',re.search(r'BCAP1\[\] = \{(.*?)\};',source,re.S).group(1))
 key=re.search(r'KEY_A = "([0-9A-F]{64})"',source).group(1)
 assert len(captures)==28
 header='// Derived MIT test data; never a production key.\nstatic const char* CaptureKey="'+key+'";\nstatic const char* CaptureBursts[]={'+','.join('"'+v+'"' for v in captures)+'};\n'
 (root/'capture-vectors.hpp').write_text(header)
 objects=[]
 for n,path in enumerate([vendor/'ambeFec.c',a.reference/'core/dmr/dmrAes.c',a.reference/'core/dmr/dmrPrivacy.c']):
  obj=root/(str(n)+'.o');objects.append(str(obj))
  subprocess.run(['gcc','-std=gnu99','-O2','-Wall','-Wextra','-Wno-unused-parameter','-I'+str(vendor),'-I'+str(a.reference/'core'),'-I'+str(a.reference/'hal'),'-c',str(path),'-o',str(obj)],check=True)
 binary=root/'voice-test'
 subprocess.run(['g++','-std=c++17','-O2','-Wall','-Wextra','-Werror','-UNDEBUG','-fsanitize=undefined','-fno-sanitize-recover=undefined',
  '-I'+str(P/'native/rf-privacy'),'-I'+str(vendor),'-I'+str(a.reference/'core'),'-I'+str(a.reference/'hal'),'-I'+str(root),
  str(P/'scripts/test-fixtures/rf-privacy-test.cpp'),str(P/'native/rf-privacy/BurstCipher.cpp'),*objects,'-lcrypto','-o',str(binary)],check=True)
 result=json.loads(subprocess.check_output([str(binary)],text=True))
 assert result['passed']
 result.update(checked_utc=datetime.now(timezone.utc).isoformat(),architecture=platform.machine(),reference_commit=reference['commit'],
  openssl=subprocess.check_output(['openssl','version'],text=True).strip(),undefined_behavior_sanitizer=True,undefined_behavior_sanitizer_scope="Project C++ primitive and fixture; external C objects are not instrumented",reference_manifest_matches_project_pin=True,
  source_sha256={name:sha(P/name) for name in ['native/rf-privacy/BurstCipher.cpp','native/rf-privacy/BurstCipher.hpp','scripts/test-fixtures/rf-privacy-test.cpp']},
  integrated_into_host=False,physical_radio_accessed=False,scope='Experimental full 33-byte AMBE voice transform plus late-entry MI only. No PI/LC generation, durable MI allocator, admin key configuration, Host integration, or handheld interoperability assertion.')
 a.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
