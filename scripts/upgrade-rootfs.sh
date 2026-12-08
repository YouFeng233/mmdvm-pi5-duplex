#!/bin/sh
# Execute only inside the copied ARM64 image, with its boot partition mounted.
set -eu
[ "${DMR_IMAGE_BUILD:-0}" = 1 ] || { echo 'Offline factory-image build context required; not a live updater' >&2; exit 1; }
for private in /etc/mmdvm-dmr/settings.json /etc/mmdvm-dmr/configured /var/lib/dmr-dashboard/auth.sqlite /etc/cloudflared/token /etc/mmdvm-dmr/RFPrivacy.key /etc/mmdvm-dmr/.RFPrivacy.pending; do
 [ ! -e "$private" ] && [ ! -L "$private" ] || { echo 'Configured device refused by factory-image upgrader' >&2; exit 1; }
done
[ "$(dpkg --print-architecture)" = arm64 ]
[ -f /etc/dmr-headless-image ]
mountpoint -q /boot/firmware
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=a
report=/run/dmr-upgrade
install -d -m 755 "$report"
dpkg-query -W -f='${binary:Package}\t${Version}\t${Architecture}\n' > "$report/packages-before.tsv"
apt-mark showhold > "$report/holds-before.txt"
apt-get -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update > "$report/apt-update.log" 2>&1
apt-get -s -o Dpkg::Options::=--force-confold full-upgrade > "$report/upgrade-plan.log" 2>&1
apt-get -y -o Acquire::Retries=3 -o Dpkg::Options::=--force-confold full-upgrade > "$report/full-upgrade.log" 2>&1
apt-get check > "$report/dependency-check.log" 2>&1
dpkg --audit > "$report/dpkg-audit.txt"
[ ! -s "$report/dpkg-audit.txt" ]
apt-get -s full-upgrade > "$report/remaining-upgrades.log" 2>&1
if grep -Eq '^(Inst|Remv) ' "$report/remaining-upgrades.log"; then
 echo 'Pending upgrades remain' >&2; exit 1
fi
apt-mark showhold > "$report/holds-after.txt"
[ ! -s "$report/holds-after.txt" ] || { echo 'Held packages need review' >&2; exit 1; }
dpkg-query -W -f='${binary:Package}\t${Version}\t${Architecture}\n' > "$report/packages-after.tsv"
apt-cache policy linux-image-rpi-2712 linux-image-rpi-v8 raspi-firmware chromium openssh-server systemd nginx tailscale cloudflared > "$report/important-package-policy.txt"
python3 - <<'PY'
from pathlib import Path
import datetime,gzip,hashlib,json,re
r=Path('/run/dmr-upgrade')
def packages(name):
 return {parts[0]:{'version':parts[1],'architecture':parts[2]} for line in (r/name).read_text().splitlines() if len(parts:=line.split('\t'))==3}
a=packages('packages-before.tsv');b=packages('packages-after.tsv')
changes=[{'package':name,'before':a.get(name),'after':b.get(name)} for name in sorted(a.keys()|b.keys()) if a.get(name)!=b.get(name)]
sources={str(p):p.read_text() for p in [Path('/etc/apt/sources.list'),*sorted(Path('/etc/apt/sources.list.d').glob('*'))] if p.is_file() and p.suffix in ('.list','.sources')}
boot=Path('/boot/firmware')
files=['kernel8.img','kernel_2712.img','initramfs8','initramfs_2712','bcm2712-rpi-5-b.dtb']
assert all((boot/f).is_file() for f in files),files
versions={}
for f in ['kernel8.img','kernel_2712.img']:
 data=(boot/f).read_bytes();data=gzip.decompress(data) if data[:2]==b'\x1f\x8b' else data
 versions[f]=re.search(rb'Linux version ([^ \x00]+)',data).group(1).decode()
report={'boot_kernel_versions':versions,'checked_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'method':'apt-get update (all repositories required) and full-upgrade','remaining_upgrades':0,'held_packages':[],'dpkg_audit_clean':True,'dependency_check_passed':True,'package_changes':changes,'changed_package_count':len(changes),'installed_package_count':len(b),'sources':sources,'kernel_module_directories':sorted(p.name for p in Path('/lib/modules').iterdir()),'boot_sha256':{f:hashlib.sha256((boot/f).read_bytes()).hexdigest() for f in files}}
(r/'upgrade-verification.json').write_text(json.dumps(report,indent=2)+'\n')
# Package postinsts may generate machine-specific state; keep factory images unique.
for pattern in ('ssh_host_*_key','ssh_host_*_key.pub'):
 for p in Path('/etc/ssh').glob(pattern):p.unlink()
Path('/etc/machine-id').write_text('')
p=Path('/var/lib/dbus/machine-id');p.unlink(missing_ok=True);p.symlink_to('/etc/machine-id')
Path('/var/lib/systemd/random-seed').unlink(missing_ok=True)
PY
apt-get clean
