#!/bin/sh
# Runs only inside the copied ARM64 Raspberry Pi OS root filesystem.
set -eu
[ "$(dpkg --print-architecture)" = arm64 ]
[ -f /opt/dmr-install/upstream.lock.json ]
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 update
apt-get -y -o Dpkg::Options::=--force-confold full-upgrade
apt-get install -y --no-install-recommends ca-certificates curl python3 python3-paho-mqtt mosquitto libmosquitto1 chromium nginx-light ddclient rpi-connect wayvnc systemd-timesyncd fonts-noto-cjk python3-luma.oled fonts-dejavu-core i2c-tools iputils-ping
curl --fail --location --retry 3 --max-time 180 https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg -o /usr/share/keyrings/tailscale-archive-keyring.gpg
curl --fail --location --retry 3 --max-time 180 https://pkgs.tailscale.com/stable/debian/trixie.tailscale-keyring.list -o /etc/apt/sources.list.d/tailscale.list
curl --fail --location --retry 3 --max-time 180 https://pkg.cloudflare.com/cloudflare-main.gpg -o /usr/share/keyrings/cloudflare-main.gpg
printf '%s\n' 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' > /etc/apt/sources.list.d/cloudflared.list
apt-get -o Acquire::Retries=3 update
apt-get install -y --no-install-recommends tailscale cloudflared
install -d -m 0750 /etc/cloudflared
for name in mmdvm dmr-dashboard dmr-ids cloudflared dmr-oled; do
 getent passwd "$name" >/dev/null || useradd --system --user-group --home-dir "/var/lib/$name" --shell /usr/sbin/nologin "$name"
done
getent passwd dmr-screen >/dev/null || useradd --create-home --user-group --shell /bin/bash --groups video,audio,render,input dmr-screen
passwd -l dmr-screen
usermod -aG dialout mmdvm
getent group i2c >/dev/null || groupadd --system i2c
usermod -aG i2c dmr-oled
install -d -m 755 /etc/modules-load.d
printf '%s\n' i2c-dev > /etc/modules-load.d/dmr-oled.conf
install -d -m 755 /opt/dmr-dashboard /etc/mmdvm-dmr /etc/dmr-dashboard /etc/systemd/timesyncd.conf.d /home/dmr-screen/.config/autostart
cp -a /opt/dmr-install/dashboard/dmr_dashboard /opt/dmr-dashboard/
DMR_IMAGE_BUILD=1 python3 /opt/dmr-install/scripts/install-core.py --artifacts /opt/dmr-install/arm64 --lock /opt/dmr-install/upstream.lock.json --patch /opt/dmr-install/patches/host-dmr-only.patch --destination /usr/local/bin
install -m 644 /opt/dmr-install/deploy/systemd/*.service /opt/dmr-install/deploy/systemd/*.timer /etc/systemd/system/
for unit in systemd-networkd-wait-online.service NetworkManager-wait-online.service; do
 install -d -m 755 "/etc/systemd/system/$unit.d"
 install -m 644 "/opt/dmr-install/deploy/systemd/$unit.d/20-dmr-timeout.conf" "/etc/systemd/system/$unit.d/"
done
install -d -m 755 /etc/systemd/system-preset
install -m 644 /opt/dmr-install/deploy/systemd/00-dmr-defaults.preset /etc/systemd/system-preset/
chown -R root:root /opt/dmr-dashboard
find /opt/dmr-dashboard -type d -exec chmod 755 {} +
find /opt/dmr-dashboard -type f -exec chmod 644 {} +
install -m 644 /opt/dmr-install/deploy/time/10-dmr.conf /etc/systemd/timesyncd.conf.d/
install -m 644 /opt/dmr-install/deploy/mosquitto/dmr-local.conf /etc/mosquitto/conf.d/
install -m 755 /opt/dmr-install/deploy/kiosk/dmr-kiosk /usr/local/bin/dmr-kiosk
install -m 755 /opt/dmr-install/deploy/dmr-remote /usr/local/sbin/dmr-remote
install -m 644 /opt/dmr-install/deploy/kiosk/dmr-dashboard.desktop /home/dmr-screen/.config/autostart/
chown -R dmr-screen:dmr-screen /home/dmr-screen/.config
# Read-only LAN proxy. HTTPS remote proxies go directly to localhost:8080.
rm -f /etc/nginx/sites-enabled/default
cat > /etc/nginx/sites-available/dmr-dashboard <<'EOF'
server {
 listen 80 default_server;
 listen [::]:80 default_server;
 server_name _;
 client_max_body_size 8k;
 location / {
  limit_except GET { deny all; }
  proxy_pass http://127.0.0.1:8080;
  proxy_set_header Host $host;
  proxy_set_header X-Forwarded-Proto http;
 }
}
EOF
ln -s ../sites-available/dmr-dashboard /etc/nginx/sites-enabled/dmr-dashboard
cat > /etc/dmr-dashboard/environment <<'EOF'
# Comma-separated exact HTTPS origins; supports Tailscale and Cloudflare together.
DMR_PUBLIC_ORIGINS=
EOF
# The official first-boot wizard creates a personal OS administrator first.
# On a later boot, switch automatic desktop login to the locked kiosk account.
install -m 755 /opt/dmr-install/deploy/kiosk/dmr-desktop-setup /usr/local/sbin/
# Free Pi 5 GPIO14/15 for the HAT without enabling a serial login console.
python3 - <<'PY'
from pathlib import Path
p=Path('/boot/firmware/cmdline.txt');items=p.read_text().split()
p.write_text(' '.join(x for x in items if not x.startswith(('console=serial','console=ttyAMA','console=ttyS'))) + '\n')
p=Path('/boot/firmware/config.txt');s=p.read_text()
s+='\n# DMR duplex HAT UART on Pi 5 GPIO14/15\n[pi5]\ndtoverlay=uart0-pi5\n# Earlier cooling for the desk enclosure\ndtparam=fan_temp0=40000\ndtparam=fan_temp1=43000\ndtparam=fan_temp2=46000\ndtparam=fan_temp3=50000\n[all]\nenable_uart=1\ndtparam=i2c_arm=on\n'
p.write_text(s)
Path('/etc/hostname').write_text('dmr-pi5\n')
p=Path('/etc/hosts');p.write_text(p.read_text().replace('raspberrypi','dmr-pi5'))
Path('/etc/timezone').write_text('Australia/Perth\n')
PY
ln -sf /usr/share/zoneinfo/Australia/Perth /etc/localtime
systemctl enable dmr-cloudflared mosquitto nginx dmr-dashboard dmr-control dmr-oled dmr-fan dmr-wifi-country dmr-ids-update.timer mmdvm-dmr-host mmdvm-dmr-gateway dmr-desktop-setup systemd-timesyncd
systemctl disable tailscaled ddclient || true
# Apply the requested preset system account and separate Web onboarding.
install -m 755 /opt/dmr-install/deploy/headless-setup /usr/local/sbin/dmr-headless-setup
/usr/local/sbin/dmr-headless-setup
DMR_IMAGE_BUILD=1 /bin/sh /opt/dmr-install/scripts/install-appliance-features.sh
# Limit local journal writes on TF storage.
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/dmr.conf <<'EOF'
[Journal]
SystemMaxUse=100M
RuntimeMaxUse=32M
EOF
nginx -t
PYTHONPATH=/opt/dmr-dashboard python3 -c 'from dmr_dashboard.server import handler; from dmr_dashboard.control import Controller; from dmr_dashboard.settings import validate'
python3 - <<'PY'
from pathlib import Path
import json,platform,datetime
manifest={'name':'DMR Pi 5 Desktop','status':'development-unverified-hardware','architecture':'arm64',
'base_release':'2026-12-02','base_sha256':'8a224ffdf4c755418d74419a0e5a3a73e3017f546e4d8af1b95a0696fdb240b5',
'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
'upstreams':json.loads(Path('/opt/dmr-install/upstream.lock.json').read_text()),
'build':json.loads(Path('/opt/dmr-install/arm64/build-result.json').read_text()),
'notes':['RF/UART/PoE/fan/display require physical Pi 5 testing','Remote services require user account linking','Preset pi-star system account; independent Web administrator onboarding']}
Path('/etc/dmr-image.json').write_text(json.dumps(manifest,indent=2)+'\n')
PY
apt-get clean