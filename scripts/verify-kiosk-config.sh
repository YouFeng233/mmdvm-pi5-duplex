#!/bin/sh
set -eu
image=/image/dmr-pi5-dev.img
[ -f "$image" ] && [ ! -b "$image" ]
set -- $(python3 -c 'import struct; b=open("/image/dmr-pi5-dev.img","rb").read(512); assert b[510:]==b"\x55\xaa"; p=struct.unpack_from("<II",b,446+16+8); print(p[0]*512,p[1]*512)')
root=$(mktemp -d /tmp/dmr-kiosk-test.XXXXXX)
scratch=$(mktemp -d /tmp/dmr-kiosk-state.XXXXXX)
loop=$(losetup --find --show --read-only --offset "$1" --sizelimit "$2" "$image")
cleanup() { umount -R "$root" 2>/dev/null || true; losetup -d "$loop"; }
trap cleanup EXIT INT TERM
mount -o ro,noload "$loop" "$root"
cp -a "$root/etc/lightdm" "$scratch/lightdm"
for path in etc/lightdm etc/sudoers.d var/lib run tmp; do mount -t tmpfs tmpfs "$root/$path"; done
cp -a "$scratch/lightdm/." "$root/etc/lightdm/"
mount --bind /project/deploy/kiosk/dmr-desktop-setup "$root/usr/local/sbin/dmr-desktop-setup"
chroot "$root" /usr/sbin/lightdm --show-config > /results/kiosk-before.txt 2>&1
mkdir -p "$root/tmp/testbin"
cat > "$root/tmp/testbin/getent" <<'EOF'
#!/bin/sh
if [ "$1" = passwd ] && [ "$2" = 1000 ]; then
 echo 'fixture-admin:x:1000:1000:Fixture:/home/fixture:/bin/bash'
else
 /usr/bin/getent "$@"
fi
EOF
chmod 755 "$root/tmp/testbin/getent"
printf 'fixture-admin ALL=(ALL) NOPASSWD: ALL\n' > "$root/etc/sudoers.d/010_pi-nopasswd"
chroot "$root" /usr/bin/env PATH=/tmp/testbin:/usr/sbin:/usr/bin:/sbin:/bin /usr/local/sbin/dmr-desktop-setup
chroot "$root" /usr/sbin/lightdm --show-config > /results/kiosk-after.txt 2>&1
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import os,json
text=Path('/results/kiosk-after.txt').read_text()
r=Path(os.environ['ROOT'])
checks={'computed_autologin_is_screen_user':'autologin-user=dmr-screen' in text,
'computed_session_is_wayland':'autologin-session=rpd-labwc' in text,
'old_wizard_autologin_removed':'autologin-user=rpi-first-boot-wizard' not in text,
'guest_disabled':'allow-guest=false' in text,
'personal_admin_requires_sudo_password':not (r/'etc/sudoers.d/010_pi-nopasswd').exists(),
'ready_marker':(r/'var/lib/dmr-desktop/ready').is_file()}
result={'checks':checks,'passed':all(checks.values()),'scope':'Actual ARM64 LightDM parser with temporary configuration and UID fixture; base image read-only'}
Path('/results/kiosk-verification.json').write_text(json.dumps(result,indent=2)+'\n')
assert result['passed'],result
PY