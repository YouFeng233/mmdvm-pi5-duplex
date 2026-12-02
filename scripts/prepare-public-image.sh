#!/bin/sh
# Produce a separate public preview. Never modify the tested personal candidate.
set -eu
base=/candidate/dmr-pi5-dev.img
image=/output/dmr-pi5-dev.img
[ -f "$base" ] && [ ! -b "$base" ]
[ ! -e "$image" ] || { echo 'Public output already exists; refusing overwrite' >&2; exit 1; }
cp --reflink=auto --sparse=always "$base" "$image"
set -- $(python3 -c 'import struct; b=open("/output/dmr-pi5-dev.img","rb").read(512); assert b[510:]==b"\x55\xaa"; p=struct.unpack_from("<II",b,446+16+8); print(p[0]*512,p[1]*512)')
root=$(mktemp -d /tmp/dmr-public.XXXXXX)
loop=$(losetup --find --show --offset "$1" --sizelimit "$2" "$image")
cleanup() { umount "$root" 2>/dev/null || true; losetup -d "$loop"; rmdir "$root" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
mount "$loop" "$root"
ROOT="$root" python3 - <<'PY'
from pathlib import Path
import os,json,shutil
root=Path(os.environ['ROOT']).resolve()
assert (root/'etc/dmr-image.json').is_file()
assert not (root/'etc/dmr-ui-selftest-image').exists()
assert not (root/'etc/dmr-power-selftest-image').exists()
assert not (root/'usr/local/bin/chromium').exists()
assert not (root/'etc/systemd/system.conf.d/zzzz-dmr-qemu.conf').exists()
assert not (root/'etc/mmdvm-dmr/configured').exists()
assert not (root/'var/lib/dmr-dashboard/auth.sqlite').exists()
identities=root/'var/lib/dmr-ids'
assert not identities.is_symlink() and identities.resolve().is_relative_to(root)
for entry in identities.iterdir():
    if entry.is_symlink() or entry.is_file():
        entry.unlink()
    elif entry.is_dir():
        shutil.rmtree(entry)
    else:
        raise RuntimeError('Unexpected identity-directory entry')
manifest=json.loads((root/'etc/dmr-image.json').read_text())
manifest['variant']='public-preview-download-identities-on-first-boot'
manifest['identity_seed']=False
manifest['identity_update_policy']='check age hourly; first online boot downloads; later download when >= three days old'
(root/'etc/dmr-image.json').write_text(json.dumps(manifest,indent=2)+'\n')
Path('/output/image-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
checks={'no_identity_database':not (identities/'current').exists(),
        'identity_directory_empty':not list(identities.iterdir()),
        'no_auth_database':not (root/'var/lib/dmr-dashboard/auth.sqlite').exists(),
        'no_dmr_settings':not (root/'etc/mmdvm-dmr/settings.json').exists(),
        'no_tunnel_token':not (root/'etc/cloudflared/token').exists()}
assert all(checks.values()),checks
Path('/output/public-factory-checks.json').write_text(json.dumps(checks,indent=2)+'\n')
PY
sync
umount "$root"
# Clear deleted data from free ext4 blocks before publishing the image file.
e2fsck -f -y "$loop" || [ "$?" -eq 1 ]
zerofree "$loop"
e2fsck -f -n "$loop"
printf 'Public preview prepared without bundled user-directory data\n'