#!/bin/sh
# Offline factory-image provisioning only; never use on a configured live device.
set -eu
[ "${DMR_IMAGE_BUILD:-0}" = 1 ] || { echo 'Offline image-build context required' >&2; exit 1; }
[ "$(id -u)" = 0 ]
[ "$(dpkg --print-architecture)" = arm64 ]
[ ! -e /etc/mmdvm-dmr/settings.json ]
[ ! -e /var/lib/dmr-dashboard/auth.sqlite ]
[ ! -e /etc/mmdvm-dmr/Host.ini ]
[ ! -e /etc/mmdvm-dmr/Gateway.ini ]
for private in RFPrivacy.key Privacy.json .RFPrivacy.pending; do
 [ ! -e "/etc/mmdvm-dmr/$private" ] && [ ! -L "/etc/mmdvm-dmr/$private" ]
done
mountpoint -q /boot/firmware
missing=''
for package in python3-venv python3-smbus2 python3-cbor2 python3-luma.oled fonts-dejavu-core iputils-ping i2c-tools iw wireless-regdb; do
 if [ "$(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true)" != 'install ok installed' ]; then missing="$missing $package"; fi
done
if [ -n "$missing" ]; then
 apt-get -o Acquire::Retries=3 -o APT::Update::Error-Mode=any update
 DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $missing
fi
/bin/sh /opt/dmr-install/scripts/install-oled-runtime.sh /opt/dmr-install/vendor/oled-wheels
getent group i2c >/dev/null || groupadd --system i2c
getent passwd dmr-oled >/dev/null || useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin dmr-oled
usermod -aG i2c dmr-oled
install -d -m 755 /etc/modules-load.d
printf '%s\n' i2c-dev > /etc/modules-load.d/dmr-oled.conf
install -d -m 700 /etc/NetworkManager/system-connections
install -m 644 /opt/dmr-install/deploy/systemd/*.service /opt/dmr-install/deploy/systemd/*.timer /etc/systemd/system/
install -m 644 /opt/dmr-install/deploy/systemd/00-dmr-defaults.preset /etc/systemd/system-preset/
python3 - <<'PY'
from pathlib import Path
p=Path('/boot/firmware/config.txt');text=p.read_text()
begin='# BEGIN DMR DESK PERIPHERALS';end='# END DMR DESK PERIPHERALS'
if begin in text:
 before,remaining=text.split(begin,1)
 if end not in remaining:raise RuntimeError('Incomplete DMR peripherals block')
 text=before+remaining.split(end,1)[1].lstrip('\n')
text+='\n'+begin+'\n[pi5]\ndtparam=fan_temp0=40000\ndtparam=fan_temp1=43000\ndtparam=fan_temp2=46000\ndtparam=fan_temp3=50000\n[all]\ndtparam=i2c_arm=on\n'+end+'\n'
p.write_text(text)
PY
install -m 755 /opt/dmr-install/scripts/plan-device-update.py /usr/local/sbin/dmr-update-plan
python3 -B /opt/dmr-install/scripts/install-update-runtime.py
systemctl enable dmr-app-recover.service dmr-oled.service dmr-fan.service dmr-wifi-country.service
PYTHONPATH=/opt/dmr-dashboard /opt/dmr-oled-venv/bin/python3 -B - <<'PY'
from luma.core.interface.serial import i2c
from luma.oled.device import ssd1306,ssd1309,sh1106
from dmr_dashboard.oled import frame
from dmr_dashboard.settings import DEFAULTS,oled_config
image=frame({},oled_config(DEFAULTS),(128,64))
assert image.size==(128,64)
PY

# Optional monitoring, enabled explicitly by the image builder.
if [ "${DMR_INSTALL_NETDATA:-0}" = 1 ]; then /bin/sh /opt/dmr-install/scripts/install-netdata.sh; fi
