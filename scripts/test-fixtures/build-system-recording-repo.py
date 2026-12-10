#!/usr/bin/python3 -B
"""Synthetic signed APT repository. No production key, kernel or firmware."""
import datetime,gzip,hashlib,json,os,subprocess,tempfile
from email.utils import format_datetime
from pathlib import Path

def authorized():
    return (os.name=='posix' and os.geteuid()==0 and os.environ.get('DMR_SYSTEM_RECORDING_TEST')=='isolated'
            and set(os.listdir('/sys/class/net'))=={'lo'}
            and Path('/run/apt-test-signing').is_mount() and not Path('/run/apt-test-signing').is_symlink()
            and Path('/results').is_mount() and not Path('/results').is_symlink())
if __name__=='__main__' and not authorized():raise SystemExit('Requires an explicitly marked disposable no-network APT signing container')

def run(args,**kwargs):return subprocess.run(args,check=True,capture_output=True,**kwargs).stdout

def build():
    if not authorized():raise ValueError('Explicitly mounted isolated signing container required')
    out=Path('/results/repo');out.mkdir(exist_ok=False)
    repo=out/'debian';pool=repo/'pool/main/d/linux-dmr-system-selftest';pool.mkdir(parents=True)
    fake=datetime.datetime(2026,12,1,tzinfo=datetime.timezone.utc)
    epoch=str(int(fake.timestamp()))+'!'
    with tempfile.TemporaryDirectory(dir='/run/apt-test-signing') as home,tempfile.TemporaryDirectory(prefix='dmr-test-deb-') as work:
        gpg=['/usr/bin/gpg','--homedir',home,'--batch','--pinentry-mode','loopback','--passphrase','','--faked-system-time',epoch]
        run([*gpg,'--quick-gen-key','DMR disposable APT test <apt-selftest@invalid>','rsa2048','sign','0'])
        public=run([*gpg,'--export']);(out/'test-archive-keyring.gpg').write_bytes(public)
        for version in ('1.0','2.0'):
            package=Path(work)/version;(package/'DEBIAN').mkdir(parents=True)
            (package/'DEBIAN/control').write_text('Package: linux-dmr-system-selftest\nVersion: '+version+'\nArchitecture: all\nMaintainer: Disposable DMR test <apt-selftest@invalid>\nDescription: Isolated fake kernel-name package; no boot, firmware or service writes\n')
            script="""#!/bin/sh
set -eu
[ -f /etc/dmr-system-recording-selftest-image ] || exit 93
grep -q '^Protocol=null$' /etc/mmdvm-dmr/Host.ini || exit 94
mkdir -p /var/lib/dmr-system-selftest
[ ! -e /var/lib/dmr-system-selftest/fail ] || exit 23
printf '%s\\n' VERSION >> /var/lib/dmr-system-selftest/commits
""".replace('VERSION',version)
            post=package/'DEBIAN/postinst';post.write_text(script);post.chmod(0o755)
            data=package/'usr/share/dmr-system-selftest/version';data.parent.mkdir(parents=True);data.write_text(version+'\n')
            run(['/usr/bin/dpkg-deb','--root-owner-group','--build',str(package),str(pool/('linux-dmr-system-selftest_'+version+'_all.deb'))])
        directory=repo/'dists/trixie/main/binary-arm64';directory.mkdir(parents=True)
        packages=run(['/usr/bin/dpkg-scanpackages','--multiversion','pool','/dev/null'],cwd=repo)
        (directory/'Packages').write_bytes(packages);(directory/'Packages.gz').write_bytes(gzip.compress(packages,mtime=0))
        release=repo/'dists/trixie/Release'
        text='Origin: Debian\nLabel: DMR disposable test only\nSuite: trixie\nCodename: trixie\nDate: '+format_datetime(fake,usegmt=True)+'\nArchitectures: arm64 all\nComponents: main\nDescription: Signed localhost-only test repository\n'
        for label,algorithm in (('MD5Sum','md5'),('SHA256','sha256')):
            text+=label+':\n'
            for path in (directory/'Packages',directory/'Packages.gz'):
                raw=path.read_bytes();text+=' '+hashlib.new(algorithm,raw).hexdigest()+' '+str(len(raw))+' '+str(path.relative_to(release.parent))+'\n'
        release.write_text(text)
        run([*gpg,'--digest-algo','SHA256','--clearsign','--output',str(release.with_name('InRelease')),str(release)])
        run([*gpg,'--verify',str(release.with_name('InRelease'))])
        files={str(p.relative_to(out)):hashlib.sha256(p.read_bytes()).hexdigest() for p in out.rglob('*') if p.is_file()}
        result={'scope':'Synthetic signed localhost APT fixture, not production software or a kernel image','files_sha256':files,'package':'linux-dmr-system-selftest','versions':['1.0','2.0'],'private_key_output':False,'signature_verified':True,'external_network':False}
        (out/'fixture.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'prepared':True,'signature_verified':True,'private_key_output':False,'files':len(files)}))
if __name__=='__main__':build()
