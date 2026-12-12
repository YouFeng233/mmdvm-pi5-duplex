# SPDX-License-Identifier: GPL-2.0-or-later
"""Install disabled, unprovisioned SIP services into a new offline image."""
import os
from pathlib import Path
import sys


def install(root):
    if not root.is_absolute() or root.resolve() != root or root == Path("/"):
        raise ValueError("Expected an offline root")
    def path(name):
        target = root/name
        if target.resolve() != target:
            raise ValueError("Unexpected image symlink")
        return target

    units = path("etc/systemd/system")
    secret = "var/lib/systemd/credential.secret"
    if not units.is_dir() or not path("etc/dmr-image.json").is_file():
        raise ValueError("Missing factory tree")
    for name in (secret,"etc/credstore.encrypted/dmr-sip-line","etc/mmdvm-dmr/sip-policy",
                 "etc/mmdvm-dmr/sip-route-v1","etc/mmdvm-dmr/configured"):
        if os.path.lexists(path(name)):
            raise ValueError("Refusing provisioned image")
    if any(path("etc/mmdvm-dmr").glob("sip-*")):
        raise ValueError("Found SIP configuration")
    lock_rule = path("etc/tmpfiles.d/dmr-sip-lock.conf")
    if os.path.lexists(lock_rule):
        raise ValueError("Unexpected existing SIP maintenance rule")
    files = {lock_rule: Path(__file__).with_name("linked-lock.tmpfiles").read_bytes()}
    for name in ("dmr-sip-line.service","dmr-sip-switch.service"):
        if any(units.glob("*.wants/"+name)) or os.path.lexists(units/name):
            raise ValueError("Unexpected existing SIP service")
        files[units/name] = Path(__file__).with_name(name).read_bytes()
    files[units/"dmr-sip-key.service"] = b"""[Unit]
Description=Create device-local credentials key
ConditionPathExists=!/var/lib/systemd/credential.secret
Before=dmr-control.service

[Service]
Type=oneshot
ExecStart=/usr/bin/systemd-creds setup
UMask=0077
"""
    wants = path("etc/systemd/system/dmr-control.service.wants")
    lock_rule.parent.mkdir(mode=0o755, exist_ok=True)
    wants.mkdir(exist_ok=True)
    path("etc/credstore.encrypted").mkdir(mode=0o700,exist_ok=True)
    for target,data in files.items():
        with target.open("xb") as out:
            out.write(data)
        target.chmod(0o644)
    (wants/"dmr-sip-key.service").symlink_to("../dmr-sip-key.service")


if __name__ == "__main__":
    install(Path(sys.argv[1]))
