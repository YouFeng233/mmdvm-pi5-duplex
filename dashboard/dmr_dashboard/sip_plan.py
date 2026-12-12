"""Permanent local SIP numbering. Only explicitly enabled presets may dial."""
BASE = 16_000_000
SIZE = 1_000
LAST = BASE + SIZE - 1
END_ALL = BASE + 99
HANGUP = BASE + 98
DECLINE = BASE + 97
REPLY = BASE + 96
RING_GROUP = BASE + 95
OLD_RING = 20
PRESETS = tuple(BASE + n for n in range(1,17))
PHONE, SECOND = PRESETS[:2]
EXTENSIONS = ("21","22")
PRESET_FILE = "sip-presets-v1.json"


def fingerprint():
    """Protocol fields only. Translation changes must not break pairing."""
    import hashlib
    import json
    data = (describe()["version"], BASE, LAST, OLD_RING, END_ALL, HANGUP,
            DECLINE, REPLY, RING_GROUP, PRESETS, EXTENSIONS, PRESET_FILE)
    return hashlib.sha256(json.dumps(data,separators=(",",":")).encode()).hexdigest()


def local(number):
    return BASE <= number <= LAST


def describe():
    """Ordered, disjoint ranges. Reservations cannot trigger actions."""
    rows = []

    def add(lo,hi,kind,name,zh,en,preset=0,key=False):
        rows.append(dict(first=BASE+lo,last=BASE+hi,kind=kind,name=name,
                         zh=zh,en=en,preset=preset,key=key))

    add(0,0,"PC","SIP Desk","本地总机预留","Reserved for the local switchboard")
    for n in range(1,len(PRESETS)+1):
        add(n,n,"PC",f"SIP Dial {n:02}",f"外呼预设 {n:02}",f"Outbound preset {n:02}",n)
    add(17,49,"PC","","外呼预设 17–49 预留","Reserved for presets 17–49")
    add(50,79,"—","","通话服务扩展预留","Call service expansion")
    add(80,89,"PC","","维护与诊断预留","Reserved maintenance and diagnostics")
    add(90,92,"PC","","通话功能预留","Reserved call controls")
    add(93,93,"PC","SIP Status","线路状态预留","Reserved for status")
    add(94,94,"PC","SIP Echo","回声测试预留","Reserved for echo")
    add(95,95,"TG","SIP Ring","双时隙来电提示","Ring on both slots",key=True)
    add(96,96,"PC","SIP Reply","来电私呼回话，空闲不拨号","Inbound reply only, no idle dial",key=True)
    add(97,97,"PC","SIP Decline","拒接待接来电","Decline while ringing",key=True)
    add(98,98,"PC","SIP Hangup","挂断当前通话","End current call",key=True)
    add(99,99,"PC","SIP End All","结束全部电话，保留注册","End all calls, stay registered",key=True)
    add(100,100,"—","","分机段首禁用","Extension marker")
    add(101,120,"PC","","分机 01–20 预留","Reserved extensions 01–20")
    for ext in EXTENSIONS:
        n = 100+int(ext)
        add(n,n,"PC",f"SIP Ext {ext}",f"分机 {ext} 预留",f"Reserved extension {ext}")
    add(123,199,"PC","","分机 23–99 预留","Reserved extensions 23–99")
    add(200,299,"TG","","附加振铃组预留","Additional ring groups")
    add(300,399,"PC","","语音服务预留","Voice services")
    add(400,899,"—","","未来扩展，默认禁用","Future expansion, disabled")
    add(900,999,"—","","仅限隔离实验","Isolated tests only")
    return dict(version=1,first=BASE,last=LAST,rows=rows)
