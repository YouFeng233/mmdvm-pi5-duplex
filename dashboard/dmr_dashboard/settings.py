"""Allowlisted DMR settings. No arbitrary INI keys or shell commands."""
import copy
import ipaddress
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

OLED_MODELS = {"off":None,"ssd1306_128x64":("ssd1306",128,64),"ssd1306_128x32":("ssd1306",128,32),"sh1106_128x64":("sh1106",128,64),"ssd1309_128x64":("ssd1309",128,64),"sh1107_128x128":("sh1107",128,128),"ssd1327_128x128":("ssd1327",128,128),"ssd1315_128x64":("ssd1315",128,64)}
OLED_DEFAULTS = {"oled_model":"off","oled_bus":1,"oled_address":"0x3c","oled_rotation":0,"oled_brightness":50,"oled_invert":False,"oled_test":False,"oled_pixel_shift":True}

def validate_oled(settings):
    if not isinstance(settings.get("oled_model"),str) or settings["oled_model"] not in OLED_MODELS:raise ValueError("不支持的 OLED 型号")
    for key,choices in (("oled_bus",range(21)),("oled_rotation",(0,180)),("oled_brightness",range(101))):
        if type(settings.get(key)) is not int or settings[key] not in choices:raise ValueError(key+" 超出有效范围")
    if settings.get("oled_address") not in ("0x3c","0x3d"):raise ValueError("OLED 地址只接受 0x3c 或 0x3d")
    for key in ("oled_invert","oled_test","oled_pixel_shift"):
        if type(settings.get(key)) is not bool:raise ValueError(key+" 必须是布尔值")
    return settings

def oled_config(settings):
    return {**{k:settings[k] for k in OLED_DEFAULTS},"station_callsign":settings["callsign"]}

DEFAULTS = {"callsign": "", "dmr_id": 0, "essid": 0, "rx_frequency": 434755000,
    "tx_frequency": 439755000, "color_code": 1, "slot1": True, "slot2": True,
    "bandwidth": 12500, "uart_port": "/dev/ttyAMA0", "uart_speed": 115200,
    "rx_offset": 0, "tx_offset": 0, "rf_level": 100,
    "master": "5051.master.brandmeister.network", "master_port": 62031,
    "ui_language": "zh-CN", "rf_whitelist_enabled": False, "rf_whitelist_ids": [],
    "network_enabled": False, "hotspot_password": "", "timezone": "Australia/Perth", "fan_profile":"cool", **OLED_DEFAULTS}

def validate(data, previous=None):
    if not isinstance(data, dict) or set(data) - set(DEFAULTS):
        raise ValueError("配置包含不支持的字段")
    result = copy.deepcopy(DEFAULTS)
    result.update(previous or {})
    result.update(data)
    if not isinstance(result["callsign"], str) or not re.fullmatch(r"[A-Z0-9/]{3,16}", result["callsign"]):
        raise ValueError("请填写有效呼号，只接受大写字母、数字和斜线")
    limits = {"dmr_id": (1, 16777215), "essid": (0, 99), "color_code": (0, 15),
              "rx_offset": (-100000, 100000), "tx_offset": (-100000, 100000),
              "rf_level": (0, 100), "master_port": (1, 65535)}
    for key, (lo, hi) in limits.items():
        value = result[key]
        if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
            raise ValueError(key + " 超出有效范围")
    for key in ("rx_frequency", "tx_frequency"):
        value = result[key]
        if not isinstance(value, int) or isinstance(value, bool) or not (136000000 <= value <= 174000000 or 400000000 <= value <= 480000000):
            raise ValueError("频率须位于 VHF 136–174 MHz 或 UHF 400–480 MHz 软件配置范围")
    for key in ("slot1", "slot2", "network_enabled"):
        if not isinstance(result[key], bool):
            raise ValueError(key + " 必须是布尔值")
    if type(result["rf_whitelist_enabled"]) is not bool:
        raise ValueError("白名单开关必须是布尔值")
    ids = result["rf_whitelist_ids"]
    if not isinstance(ids, list) or len(ids) > 500 or any(type(item) is not int or not 1 <= item <= 16777215 for item in ids):
        raise ValueError("白名单最多 500 个 ID，每项须为 1–16777215 的十进制整数")
    result["rf_whitelist_ids"] = sorted(set(ids))
    if result["rf_whitelist_enabled"] and not result["rf_whitelist_ids"]:
        raise ValueError("启用白名单前至少录入一个 DMR ID")
    if not result["slot1"] and not result["slot2"]:
        raise ValueError("至少启用一个时隙")
    if type(result["bandwidth"]) is not int or result["bandwidth"] != 12500:
        raise ValueError("DMR 信道带宽固定为 12.5 kHz")
    if result["uart_speed"] not in (9600, 19200, 38400, 57600, 115200, 460800) or type(result["uart_speed"]) is not int:
        raise ValueError("不支持的串口速率")
    if not isinstance(result["uart_port"], str) or not re.fullmatch(r"/dev/(serial[0-9]+|ttyAMA[0-9]+|ttyUSB[0-9]+|ttyACM[0-9]+)", result["uart_port"]):
        raise ValueError("只接受已知串口设备路径")
    master = result["master"]
    if not isinstance(master, str) or len(master) > 253 or not re.fullmatch(r"[a-zA-Z0-9.-]+", master) or master.startswith((".", "-")) or master.endswith((".", "-")):
        raise ValueError("主服务器必须是主机名或 IPv4 地址")
    password = result["hotspot_password"]
    if not isinstance(password, str) or len(password) > 128 or any(c in password for c in "\r\n\x00"):
        raise ValueError("热点密码格式错误")
    if result["network_enabled"] and not password:
        raise ValueError("启用 BrandMeister 前必须填写热点密码")
    if not isinstance(result["timezone"], str):
        raise ValueError("时区格式错误")
    try:
        ZoneInfo(result["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("请选择有效的 IANA 时区") from None
    if result["ui_language"] not in ("zh-CN", "en"):
        raise ValueError("不支持的界面语言")
    from .fan import PROFILES
    if not isinstance(result["fan_profile"],str) or result["fan_profile"] not in PROFILES:raise ValueError("不支持的风扇配置")
    validate_oled(result)
    return result

def public_settings(settings):
    result = {key: value for key, value in settings.items() if key != "hotspot_password"}
    result["hotspot_password_set"] = bool(settings.get("hotspot_password"))
    return result

def render(settings, *, sip_route=False):
    if type(sip_route) is not bool:
        raise ValueError("Invalid local routing mode")
    host_port, gateway_port = 62032, 62031
    if sip_route:
        from .sip_route import HOST, BRIDGE
        host_port, gateway_port = HOST, BRIDGE
    s = validate(settings)
    enabled = int(s["network_enabled"])
    repeater_id = s["dmr_id"] if s["essid"] == 0 else s["dmr_id"] * 100 + s["essid"]
    # The native Conf.cpp reader has a bounded input line. Repeated keys append IDs.
    ids = s["rf_whitelist_ids"] if s["rf_whitelist_enabled"] else []
    whitelist_lines = "".join("WhiteList=" + ",".join(map(str, ids[start:start + 40])) + "\n" for start in range(0, len(ids), 40))
    host = f"""[General]
Callsign={s['callsign']}
Id={s['dmr_id']}
Duplex=1
Timeout=180
Daemon=0

[Log]
DisplayLevel=1
MQTTLevel=1

[MQTT]
Host=127.0.0.1
Port=1883
Name=dmr-host
Auth=0
Keepalive=60

[Modem]
Protocol=uart
UARTPort={s['uart_port']}
UARTSpeed={s['uart_speed']}
RXFrequency={s['rx_frequency']}
TXFrequency={s['tx_frequency']}
TXInvert=1
RXInvert=0
PTTInvert=0
TXDelay=100
RXOffset={s['rx_offset']}
TXOffset={s['tx_offset']}
RXLevel=50
TXLevel=50
RFLevel={s['rf_level']}
Debug=0

[DMR]
Enable=1
ColorCode={s['color_code']}
Beacons=0
SelfOnly=0
{whitelist_lines}
[DMR Trunking]
Enable=0

[DMR Id Lookup]
File=/var/lib/dmr-ids/current/users.csv
Time=1

[DMR Network]
Enable=1
LocalAddress=127.0.0.1
LocalPort={host_port}
GatewayAddress=127.0.0.1
GatewayPort={gateway_port}
Slot1={int(s['slot1'])}
Slot2={int(s['slot2'])}
Jitter=360
Debug=0

[Remote Control]
Enable=0
"""
    gateway = f"""[General]
Id={s['dmr_id']}
RptAddress=127.0.0.1
RptPort=62032
LocalAddress=127.0.0.1
LocalPort=62031
Daemon=0
Debug=0

[Log]
DisplayLevel=1
MQTTLevel=1

[MQTT]
Address=127.0.0.1
Port=1883
Name=dmr-gateway
Auth=0
Keepalive=60

[Info]
Callsign={s['callsign']}
RXFrequency={s['rx_frequency']}
TXFrequency={s['tx_frequency']}
Power=1
ColorCode={s['color_code']}
Duplex=1
Slot1={int(s['slot1'])}
Slot2={int(s['slot2'])}
Latitude=0.0
Longitude=0.0
Height=0
Location=
Description=DMR duplex hotspot
URL=

[Voice]
Enabled=0

[XLX Network]
Enabled=0

[DMR Network 1]
Id={repeater_id}
Enabled={enabled}
Name=BrandMeister
Address={s['master']}
Port={s['master_port']}
Password="{s['hotspot_password']}"
PassAllTG=1
PassAllTG=2
PassAllPC=1
PassAllPC=2
Location=0
Debug=0

[Remote Commands]
Enable=0
"""
    return {"Host.ini": host, "Gateway.ini": gateway}
