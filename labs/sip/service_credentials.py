# SPDX-License-Identifier: GPL-2.0-or-later
"""Read a systemd credential snapshot without opening installed settings or secrets."""
import os
from pathlib import Path
import stat
import struct

from dmr_dashboard.sip_route import BRIDGE, GATEWAY, HOST, MARKER


def private_access(fd,info):
    mode = stat.S_IMODE(info.st_mode)
    if info.st_uid==os.geteuid() and mode in (0o400,0o600):
        return True
    # Linux systemd may use a root-owned inode with a named DynamicUser ACL.
    # Here 0440 reflects the ACL mask. Require exactly one named reader,
    # zero permissions for the group and others, and no extra ACL entries.
    if info.st_uid!=0 or mode!=0o440:
        return False
    undefined = 0xffffffff
    entries = ((1,4,undefined),(2,4,os.geteuid()),(4,0,undefined),
               (16,4,undefined),(32,0,undefined))
    expected = struct.pack("<I",2)+b"".join(struct.pack("<HHI",*e) for e in entries)
    try:
        return os.getxattr(fd,"system.posix_acl_access")==expected
    except OSError:
        return False


def credential(directory,name,limit):
    fd = os.open(directory/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or
                info.st_size>limit or not private_access(fd,info)):
            raise ValueError("Unsafe service credential")
        data = stream.read(limit+1)
        if len(data)>limit:
            raise ValueError("Oversized service credential")
        return data


def account(raw):
    # Keep every byte of the password including any leading/trailing spaces.
    if not raw.endswith(b"\n") or any(c!=10 and not 32<=c<=126 for c in raw):
        raise ValueError("Invalid line credential")
    fields = raw[:-1].split(b"\n")
    if len(fields)==8 and fields[0]==b"profile-v1" and all(fields):
        return raw
    if (len(fields)==2 and fields[0].isdigit() and len(fields[0])<=62
            and 1<=len(fields[1])<=254):
        # Same fixed registrar and auth ID as the original two-line subscriber.
        server = b"AussieBB.nms1.voice.wide.net.au"
        return b"\n".join([b"profile-v1",fields[1],server,b"5060",b"udp",
                           fields[0],fields[0],server,b""])
    raise ValueError("Expected one SIP profile")


def inputs(directory, *, trial=False):
    # Neither a saved phone number nor a successful registration is permission
    # to originate calls. Require a separate policy in the service snapshot.
    if credential(directory,"sip-route-v1",32)!=MARKER:
        raise ValueError("Missing paired local route")
    mode = credential(directory,"sip-policy",32)
    valid = (b"trial-v1\n",) if trial else (b"inbound-v1\n",b"presets-v1\n")
    if mode not in valid:
        raise ValueError("Unknown bridge policy")
    return account(credential(directory,"sip-line",2048)), mode==b"presets-v1\n"


def verify_ports(cfg):
    if (cfg["host"],cfg["bridge"],cfg["gateway"])!=(HOST,BRIDGE,GATEWAY):
        raise ValueError("Service requires the paired Host and Gateway ports")


def directories():
    source = Path(os.environ["CREDENTIALS_DIRECTORY"])
    runtime = Path(os.environ["RUNTIME_DIRECTORY"])
    if (not source.is_absolute() or not runtime.is_absolute() or
            not stat.S_ISDIR(source.lstat().st_mode) or not stat.S_ISDIR(runtime.lstat().st_mode)
            or runtime.samefile(source) or runtime.stat().st_uid!=os.geteuid()
            or runtime.stat().st_mode & 0o077):
        raise ValueError("Expected separate credentials and private runtime directories")
    return source,runtime
