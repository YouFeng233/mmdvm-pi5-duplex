"""Apply the user selected Wi-Fi regulatory country at boot."""
import json
from pathlib import Path
import subprocess

CONFIG=Path('/etc/mmdvm-dmr/WifiCountry.json')


def validate_country(value):
    known=set(json.loads(Path(__file__).with_name('static').joinpath('country-codes.json').read_text(encoding='utf-8')).values())
    if not isinstance(value,str) or value.lower() not in known or value!=value.upper():raise ValueError('请选择树莓派实际使用的国家／地区')
    return value


def main():
    if not CONFIG.exists():return
    country=validate_country(json.loads(CONFIG.read_text())['country'])
    subprocess.run(['/usr/sbin/iw','reg','set',country],check=True,timeout=5)
    subprocess.run(['/usr/bin/nmcli','radio','wifi','on'],check=True,timeout=10)

if __name__=='__main__':main()
