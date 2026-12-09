#!/bin/sh
# Explicit optional installation on a DMR Desk Debian13 ARM64 device or offline image.
set -eu
[ "$(id -u)" = 0 ]
[ -f /etc/dmr-headless-image ]
[ -f /opt/dmr-dashboard/dmr_dashboard/monitor_proxy.py ] || { echo "A dashboard with the authenticated monitoring gateway is required" >&2; exit 1; }
[ "$(dpkg --print-architecture)" = arm64 ]
. /etc/os-release
[ "$ID" = debian ] && [ "$VERSION_ID" = 13 ] && [ "$VERSION_CODENAME" = trixie ]
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")/../deploy/netdata" && pwd)
command -v curl >/dev/null
command -v gpg >/dev/null
for name in netdata.conf cloud.conf health_alarm_notify.conf; do
 if [ -e "/etc/netdata/$name" ] && [ ! -f /etc/netdata/.dmr-managed ]; then
  echo 'Existing unmanaged Netdata configuration refused' >&2; exit 1
 fi
done
work=$(mktemp -d)
# Older immutable updaters do not yet trust this additional repository.
# Keep its configuration dormant there, so ordinary system maintenance still works.
persist_repo=no
if [ -f /usr/lib/dmr-updater/dmr_dashboard/system_updates.py ] && grep -Fq "https://repository.netdata.cloud/repos/stable/debian" /usr/lib/dmr-updater/dmr_dashboard/system_updates.py; then persist_repo=yes; fi
cleanup() {
 if [ "$persist_repo" = no ] && [ -f /etc/apt/sources.list.d/netdata.sources ]; then mv /etc/apt/sources.list.d/netdata.sources /etc/apt/sources.list.d/netdata.sources.disabled; fi
 rm -f "$work/key.asc" "$work/key.gpg" "$work/plan"
 rmdir "$work"
}
trap cleanup EXIT
curl --fail --location --retry 3 --max-time 120 https://repository.netdata.cloud/netdatabot.gpg.key -o "$work/key.asc"
fingerprint=$(gpg --batch --with-colons --show-keys "$work/key.asc" 2>/dev/null | awk -F: '$1=="fpr" {print $10; exit}')
[ "$fingerprint" = 6E155DC153906B73765A74A99DD4A74CECFA8F4F ] || { echo 'Netdata signing key differs from pinned official fingerprint' >&2; exit 1; }
gpg --batch --dearmor --output "$work/key.gpg" "$work/key.asc"
install -m 644 "$work/key.gpg" /usr/share/keyrings/netdata-archive-keyring.gpg
cat > /etc/apt/sources.list.d/netdata.sources <<'EOF'
Types: deb
URIs: https://repository.netdata.cloud/repos/stable/debian/
Suites: trixie/
Architectures: arm64
Signed-By: /usr/share/keyrings/netdata-archive-keyring.gpg
EOF
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
apt-get -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update
apt-get -s --no-remove --no-install-recommends install netdata > "$work/plan"
python3 - "$work/plan" <<'PY'
from pathlib import Path
import sys
for line in Path(sys.argv[1]).read_text().splitlines():
 if line.startswith(('Remv ','Purg ')):raise SystemExit('Package removal refused')
 if line.startswith('Inst ') and line.split()[2].startswith('[') and not line.split()[1].startswith('netdata'):raise SystemExit('Unrelated existing package upgrade refused: '+line.split()[1])
PY
install -d -m 755 /etc/netdata
for name in netdata.conf cloud.conf health_alarm_notify.conf; do install -m 644 "$source_dir/$name" "/etc/netdata/$name"; done
touch /etc/netdata/.dmr-managed /etc/netdata/.opt-out-from-anonymous-statistics
install -d -m 755 /etc/systemd/system/netdata.service.d
install -m 644 "$source_dir/20-dmr-resources.conf" /etc/systemd/system/netdata.service.d/20-dmr-resources.conf
apt-get -y -o Dpkg::Options::=--force-confold --no-remove --no-install-recommends install netdata
install -d -o netdata -g netdata -m 750 /var/lib/netdata/cloud.d
install -o netdata -g netdata -m 600 "$source_dir/cloud.conf" /var/lib/netdata/cloud.d/cloud.conf
plugin_dir=''
for candidate in /usr/libexec/netdata/plugins.d /usr/lib/netdata/plugins.d; do [ ! -d "$candidate" ] || plugin_dir=$candidate; done
[ -n "$plugin_dir" ]
install -m 755 "$source_dir/dmr-hardware.plugin" "$plugin_dir/dmr-hardware.plugin"
if [ "${DMR_IMAGE_BUILD:-0}" != 1 ]; then
 systemctl daemon-reload
 systemctl enable netdata.service
 systemctl restart netdata.service
else
 systemctl enable netdata.service
fi
printf '%s\n' 'Netdata ready: /monitor/ after signing in to the DMR Web administrator.'
