#!/bin/sh
# Creates a tagged disposable test copy; never changes the source/release image.
set -eu
base=/image/dmr-pi5-dev.img
image=/output/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ ! -e "$image" ] || { echo 'Refusing overwrite' >&2; exit 1; }
printf '%s  %s\n' ca7d1d2e638b25252e0e01e182384113e7c4f06fd8be39087896b08650a38664 "$base" | sha256sum -c -
cp --reflink=auto --sparse=always "$base" "$image"
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); assert b[510:]==b"\x55\xaa"; p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
cleanup() { umount "$root" 2>/dev/null || true; losetup -d "$loop"; rmdir "$root"; }
trap cleanup EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-image.json" ] && [ ! -e "$root/etc/mmdvm-dmr/configured" ]
[ ! -e "$root/etc/dmr-ui-selftest-image" ]
cp -a /project/dashboard/dmr_dashboard/. "$root/opt/dmr-dashboard/dmr_dashboard/"
chown -R root:root "$root/opt/dmr-dashboard"
find "$root/opt/dmr-dashboard" -type d -exec chmod 755 {} +
find "$root/opt/dmr-dashboard" -type f -exec chmod 644 {} +
install -m 755 /binaries/MMDVM-Host "$root/usr/local/bin/MMDVM-Host"
install -d -m 755 "$root/opt/dmr-test" "$root/etc/systemd/system/mmdvm-dmr-host.service.d" "$root/etc/systemd/system/dmr-control.service.d"
for name in encoder inspector pty-modem-lines.so privacy-transaction-pause.so; do install -m 755 "/fixtures/$name" "$root/opt/dmr-test/$name"; done
install -m 644 /project/scripts/test-rf-forwarding.py "$root/opt/dmr-test/test-rf-forwarding.py"
install -m 755 /project/scripts/privacy-systemd-selftest.py "$root/usr/local/sbin/dmr-boot-selftest"
cat > "$root/opt/dmr-test/fail-once" <<'FAIL'
#!/bin/sh
if [ -e /run/dmr-privacy-test/fail-next ]; then
 rm -f /run/dmr-privacy-test/fail-next
 exit 1
fi
exit 0
FAIL
chmod 755 "$root/opt/dmr-test/fail-once"
cat > "$root/etc/systemd/system/mmdvm-dmr-host.service.d/privacy-test.conf" <<'HOST'
[Service]
Environment=LD_PRELOAD=/opt/dmr-test/pty-modem-lines.so
ExecStartPre=/opt/dmr-test/fail-once
HOST
cat > "$root/etc/systemd/system/dmr-control.service.d/privacy-test.conf" <<'CONTROL'
[Service]
Environment=LD_PRELOAD=/opt/dmr-test/privacy-transaction-pause.so
CONTROL
# Service-only test: the release desktop remains unchanged in the read-only source.
ln -sfn /dev/null "$root/etc/systemd/system/lightdm.service"
install -d -m 755 "$root/etc/systemd/system.conf.d"
cat > "$root/etc/systemd/system.conf.d/zzzz-dmr-qemu.conf" <<'WATCHDOG'
[Manager]
RuntimeWatchdogSec=0
RuntimeWatchdogPreSec=0
RebootWatchdogSec=0
KExecWatchdogSec=0
WATCHDOG
printf 'DISPOSABLE PRIVACY SYSTEMD TEST COPY\n' > "$root/etc/dmr-privacy-systemd-selftest-image"
touch "$root/var/lib/systemd/timesync/clock"
ROOT="$root" python3 - <<'PY'
import hashlib,json,os
from pathlib import Path
r=Path(os.environ['ROOT']);p=Path('/project');a=r/'opt/dmr-dashboard'
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
build=json.loads(Path('/binaries/build-result.json').read_text());assert sha(r/'usr/local/bin/MMDVM-Host')==build['projects']['host']['sha256']
fixture=json.loads(Path('/fixtures/manifest.json').read_text())
for name,digest in fixture['binary_sha256'].items():assert sha(r/'opt/dmr-test'/name)==digest,name
app=[*sorted((a/'dmr_dashboard').glob('*.py')),*[a/'dmr_dashboard/static'/n for n in ('settings.js','settings.html','settings.css','i18n.js','i18n-en.json')]]
source=['scripts/prepare-privacy-systemd-image.sh','scripts/privacy-systemd-selftest.py','scripts/test-rf-forwarding.py']
manifest={'base_image_sha256':'ca7d1d2e638b25252e0e01e182384113e7c4f06fd8be39087896b08650a38664','build':build,'fixture':fixture,'application_sha256':{f.relative_to(a).as_posix():sha(f) for f in app},'test_source_sha256':{n:sha(p/n) for n in source},'test_only':True}
(r/'opt/dmr-test/manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
PY
sync
printf 'DISPOSABLE_PRIVACY_SYSTEMD_IMAGE_READY\n'
