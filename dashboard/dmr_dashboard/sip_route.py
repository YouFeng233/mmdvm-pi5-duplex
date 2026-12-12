# SPDX-License-Identifier: GPL-2.0-or-later
"""Fixed local port layout. No subscriber, account handling or media injection."""
from .sip_plan import OLD_RING, local

# Keep the recorder on the public leg. Host can only talk to the interposer.
HOST, BRIDGE, GATEWAY = 62034, 62032, 62031
MARKER = b"local-v1\n"


def enabled(directory):
    """Persist routing across dashboard saves. A damaged marker cannot disable it."""
    marker = directory/"sip-route-v1"
    try:
        marker.lstat()
    except FileNotFoundError:
        try:
            previous = (directory/"Host.ini").read_bytes()
        except FileNotFoundError:
            return False
        if f"GatewayPort={BRIDGE}".encode() in previous.splitlines() or f"LocalPort={HOST}".encode() in previous.splitlines():
            raise ValueError("SIP 本地路由标记缺失，已取消配置以防止电话旁路。")
        return False
    if marker.is_symlink() or not marker.is_file() or marker.stat().st_size != len(MARKER) or marker.read_bytes() != MARKER:
        raise ValueError("SIP 本地路由标记无效。")
    return True


def reserved(packet):
    return local(packet.source) or local(packet.target) or packet.target == OLD_RING


def block_stream(blocked, packet, rf, now):
    """Account for delayed tails and address changes, scoped to slot and direction."""
    key = rf, packet.slot, packet.stream
    if not reserved(packet) and now >= blocked.get(key,0):
        return False
    blocked[key] = now + 12
    return True

def bridge_config(station, members):
    if type(members) is not list or len(members)>2:
        raise ValueError("最多允许两台手台。")
    if any(type(n) is not int or not 1<=n<=16776415 or n==OLD_RING or local(n)
           for n in (station,*members)):
        raise ValueError("请检查站点和手台 DMR ID，不能使用电话保留号段。")
    if len(set(members))!=len(members):
        raise ValueError("两台手台的 DMR ID 不能相同。")
    return dict(station=station,members=members,host=HOST,bridge=BRIDGE,gateway=GATEWAY)


def route_status(directory,settings):
    """Check the paired INIs. Never treat static configuration as live isolation."""
    from .sip_panel import read_file
    if not settings.get("dmr_id"):
        return "unconfigured"
    try:
        paired = enabled(directory)
        port,remote = (HOST,BRIDGE) if paired else (BRIDGE,GATEWAY)
        loop = "127.0.0.1"
        station = str(settings["dmr_id"])
        wanted = {
            "Host.ini":{
                "General":{"Id":station,"Duplex":"1"},
                "DMR":{"Enable":"1"},
                "DMR Network":{"LocalAddress":loop,"GatewayAddress":loop,
                               "LocalPort":str(port),"GatewayPort":str(remote),"Enable":"1",
                               "Slot1":str(int(settings["slot1"])),"Slot2":str(int(settings["slot2"]))}},
            "Gateway.ini":{
                "General":{"Id":station,"LocalAddress":loop,"RptAddress":loop,
                           "LocalPort":str(GATEWAY),"RptPort":str(BRIDGE)}}}
        for filename,sections in wanted.items():
            current = None
            seen = set()
            for line in read_file(directory/filename,65536).splitlines():
                line = line.strip()
                if line.startswith("["):
                    current = line[1:-1] if line.endswith("]") else None
                    if current in seen and current in sections:
                        return "mismatch"
                    seen.add(current)
                elif current in sections:
                    key,sep,value = line.partition("=")
                    key = key.strip()
                    if key in sections[current]:
                        if not sep or value.strip()!=sections[current][key]:
                            return "mismatch"
                        sections[current][key] = None
            if any(value is not None for section in sections.values() for value in section.values()):
                return "mismatch"
        return "paired" if paired else "direct"
    except (ValueError,OSError,KeyError,TypeError):
        return "mismatch"
