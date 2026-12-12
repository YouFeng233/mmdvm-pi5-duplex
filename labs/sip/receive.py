#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Operator-initiated ABB check. No secrets in argv, environment or account files."""
import argparse
import getpass
import os
from pathlib import Path
import resource
import subprocess
import sys


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--register-once", action="store_true", help="Register and release the idle line")
    mode.add_argument("--receive-test", action="store_true", help="Answer inbound calls for up to 15 minutes")
    args = p.parse_args()
    if os.geteuid() != 0 or not sys.stdin.isatty():
        p.error("Requires sudo from an interactive terminal")
    base = Path(__file__).resolve().parents[2]
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    subprocess.run(["/usr/bin/sha256sum","--check","--quiet","SHA256SUMS"],cwd=base,check=True)
    program = base/"sip-arm64/subscriber"
    if program.stat().st_uid or program.stat().st_mode & 0o022:
        p.error("Requires a root-owned installation")
    print("Use an idle Aussie Broadband line. Only the real SIP test will register.")
    if args.receive_test:
        print("Answers up to six incoming calls. 45 s per call, 15 min total. No RF or outbound.")
    user = getpass.getpass("VoIP username (hidden) ").strip()
    secret = getpass.getpass("VoIP password (hidden) ")
    if not (user.isascii() and user.isdigit() and len(user)<63
            and 0<len(secret)<255 and secret.isascii() and secret.isprintable()):
        p.error("Invalid account format")
    cmd = ["/usr/bin/systemd-run","--quiet","--pipe","--wait","--collect",
           "--unit=dmr-sip-incoming-check"]
    for value in ("DynamicUser=yes", "PrivateDevices=yes", "PrivateTmp=yes", "ProtectHome=yes",
                  "ProtectSystem=strict", "NoNewPrivileges=yes", "LimitCORE=0", "RuntimeMaxSec=965",
                  "CapabilityBoundingSet=", "InaccessiblePaths=-/etc/mmdvm-dmr",
                  "RestrictAddressFamilies=AF_INET AF_UNIX AF_NETLINK"):
        cmd += ["-p",value]
    cmd += [str(program),"--receive-test" if args.receive_test else "--register-once"]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        proc.stdin.write((user+"\n"+secret+"\n").encode("ascii"))
        proc.stdin.close()
        del user,secret
        try:
            return proc.wait()
        except KeyboardInterrupt:
            subprocess.run(["/usr/bin/systemctl","kill","--kill-whom=main","--signal=SIGTERM",
                            "dmr-sip-incoming-check.service"],check=False)
            return proc.wait()


if __name__=="__main__":
    sys.exit(main())
