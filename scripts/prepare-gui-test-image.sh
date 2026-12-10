#!/bin/sh
# Only create a disposable test copy. Never modify the released image.
set -eu
base=/image/dmr-pi5-dev.img
image=/output/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ ! -e "$image" ] || { echo 'Refusing overwrite' >&2; exit 1; }
cp --reflink=auto --sparse=always "$base" "$image"
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); assert b[510:]==b"\x55\xaa"; p=struct.unpack_from("<II",b,470); print(p[0]*512,p[1]*512)')
root=$(mktemp -d)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
cleanup() { umount "$root" 2>/dev/null || true; losetup -d "$loop"; rmdir "$root"; }
trap cleanup EXIT INT TERM
mount "$loop" "$root"
[ -f "$root/etc/dmr-image.json" ]
[ ! -e "$root/usr/local/bin/chromium" ]
# Source-on-baseline experiments require an explicit overlay; release image
# acceptance keeps the built application, frozen updater, units and kiosk intact.
case "${DMR_TEST_APP_OVERLAY:-0}" in
 0) ;;
 1)
cp -a /project/dashboard/dmr_dashboard/. "$root/opt/dmr-dashboard/dmr_dashboard/"
for unit in dmr-system-reboot.service dmr-app-fetch.service dmr-app-recover.service dmr-app-update@.service dmr-app-update-recover.service dmr-control.service dmr-dashboard.service dmr-oled.service dmr-ids-update.timer dmr-ids-update.service dmr-ids-refresh.service; do
 install -m 644 "/project/deploy/systemd/$unit" "$root/etc/systemd/system/$unit"
done
DMR_IMAGE_BUILD=1 python3 -B /project/scripts/install-update-runtime.py --root "$root" --source /project/dashboard/dmr_dashboard --deploy /project/deploy
install -d -m 755 "$root/etc/systemd/system/sysinit.target.wants"
ln -sf ../dmr-app-recover.service "$root/etc/systemd/system/sysinit.target.wants/dmr-app-recover.service"
python3 - "$root" <<'PY'
import hashlib,json,re,sys
from pathlib import Path
root=Path(sys.argv[1]);source=Path('/project/dashboard/dmr_dashboard/__init__.py').read_bytes()
match=re.search(rb'^__version__\s*=\s*"([^"\r\n]+)"',source,re.M)
if not match:raise ValueError('Static source revision required')
metadata={'schema':1,'dashboard_version':match[1].decode(),'source_sha256':hashlib.sha256(source).hexdigest(),'base_revision':json.loads((root/'etc/dmr-image.json').read_text())['revision']}
(root/'etc/dmr-ui-overlay.json').write_text(json.dumps(metadata,sort_keys=True)+'\n')
PY
 ;;
 *) echo 'DMR_TEST_APP_OVERLAY must be 0 or 1' >&2; exit 1 ;;
esac
if [ "${DMR_TEST_APP_OVERLAY:-0}" = 1 ]; then
chown -R root:root "$root/opt/dmr-dashboard"
find "$root/opt/dmr-dashboard" -type d -exec chmod 755 {} +
find "$root/opt/dmr-dashboard" -type f -exec chmod 644 {} +
# Keep the verified baseline's managed native programs executable.
for binary in MMDVM-Host DMRGateway; do
 [ ! -f "$root/opt/dmr-dashboard/dmr_dashboard/native/$binary" ] || chmod 755 "$root/opt/dmr-dashboard/dmr_dashboard/native/$binary"
done
fi
touch "$root/var/lib/systemd/timesync/clock"
if [ "${DMR_TEST_APP_OVERLAY:-0}" = 1 ]; then install -m 755 /project/deploy/kiosk/dmr-kiosk "$root/usr/local/bin/dmr-kiosk"; fi
install -d -m 755 "$root/usr/local/lib"
install -m 644 /project/scripts/application-channel-selftest.py "$root/usr/local/lib/dmr-application-channel-selftest.py"
if [ "${DMR_TEST_UPDATE_CHANNEL:-0}" = 1 ]; then touch "$root/etc/dmr-channel-selftest-image"; fi
if [ "${DMR_TEST_UPDATE_INDEX:-0}" = 1 ]; then touch "$root/etc/dmr-index-selftest-image"; fi
install -m 644 /project/scripts/application-update-reboot-selftest.py "$root/usr/local/lib/dmr-application-update-reboot-selftest.py"
install -m 644 /project/scripts/application-update-selftest.py "$root/usr/local/lib/dmr-application-update-selftest.py"
install -m 755 /project/scripts/gui-boot-selftest.py "$root/usr/local/sbin/dmr-boot-selftest"
if [ "${DMR_TEST_UPDATE_REBOOT:-0}" = 1 ]; then touch "$root/etc/dmr-reboot-selftest-image"; fi
case "${DMR_TEST_CALLER_BROWSER:-0}" in
 0) ;;
 1)
 [ "${DMR_TEST_APP_OVERLAY:-0}" = 0 ] || { echo 'Caller browser acceptance requires unchanged release application' >&2; exit 1; }
 install -m 644 /project/scripts/test-fixtures/caller-browser-selftest.py "$root/usr/local/lib/dmr-caller-browser-selftest.py"
 install -m 644 /project/scripts/test-fixtures/caller-browser-states.json "$root/usr/local/lib/dmr-caller-browser-states.json"
 touch "$root/etc/dmr-caller-browser-selftest-image"
 ;;
 *) echo 'DMR_TEST_CALLER_BROWSER must be 0 or 1' >&2; exit 1;;
esac
case "${DMR_TEST_RELEASE_PACKAGE:-0}" in
 0) ;;
 1)
 [ "${DMR_TEST_APP_OVERLAY:-0}${DMR_TEST_UPDATE_CHANNEL:-0}${DMR_TEST_UPDATE_INDEX:-0}${DMR_TEST_UPDATE_REBOOT:-0}" = 0000 ] || { echo 'Formal release test requires unchanged factory app/trust and no synthetic update fixtures' >&2; exit 1; }
 [ -f /application-release/application.zip ] && [ -f /application-release/release.json ]
 install -d -m 700 "$root/var/lib/dmr-release-package-selftest"
 install -m 600 /application-release/application.zip "$root/var/lib/dmr-release-package-selftest/application.zip"
 install -m 600 /application-release/release.json "$root/var/lib/dmr-release-package-selftest/release.json"
 cp -a /project "$root/var/lib/dmr-release-package-selftest/source"
 install -m 644 /project/scripts/application-release-selftest.py "$root/usr/local/lib/dmr-application-release-selftest.py"
 touch "$root/etc/dmr-release-package-selftest-image"
 ;;
 *) echo 'DMR_TEST_RELEASE_PACKAGE must be 0 or 1' >&2; exit 1;;
esac
printf 'DISPOSABLE QEMU GUI TEST COPY\n' > "$root/etc/dmr-ui-selftest-image"
cat > "$root/usr/local/bin/chromium" <<'WRAPPER'
#!/bin/sh
set -eu
mkdir -p "$HOME/.cache"
exec /usr/bin/chromium --disable-gpu --remote-debugging-port=9222 "$@"
WRAPPER
chmod 755 "$root/usr/local/bin/chromium"
# Pair with the test DTB that preserves PM/poweroff. Never ship this override.
install -d -m 755 "$root/etc/systemd/system.conf.d"
cat > "$root/etc/systemd/system.conf.d/zzzz-dmr-qemu.conf" <<'WATCHDOG'
[Manager]
RuntimeWatchdogSec=0
RuntimeWatchdogPreSec=0
RebootWatchdogSec=0
KExecWatchdogSec=0
WATCHDOG
sync