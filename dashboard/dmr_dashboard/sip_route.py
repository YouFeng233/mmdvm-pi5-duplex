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
