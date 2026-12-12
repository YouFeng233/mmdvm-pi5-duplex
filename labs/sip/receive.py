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
import time


UNIT = "dmr-sip-line.service"
RUNTIME = Path("/run/dmr-sip-line")


def line_state():
    try:
        return (RUNTIME/"state").read_text().strip()
    except FileNotFoundError:
        return "unavailable"


def active():
    result = subprocess.run(["/usr/bin/systemctl","show",UNIT,"-p","ActiveState","--value"],
                            text=True,capture_output=True,check=True)
    state = result.stdout.strip()
    if state in ("active","reloading"):
        return True
    if state in ("inactive","failed"):
        return False
    raise SystemExit("SIP line changing state. No separate registration attempted.")


def control(args):
    if args.status:
        print("SIP line",line_state())
        return
    if not (args.echo_once or args.cancel_echo):
        raise SystemExit("Persistent SIP line in use. No separate registration attempted.")
    if args.echo_once and line_state()!="standby":
        raise SystemExit("Line is not ready or another check is active")
    sig = "SIGUSR2" if args.cancel_echo else "SIGUSR1"
    subprocess.run(["/usr/bin/systemctl","kill","--kill-whom=main","--signal="+sig,UNIT],
                   check=True)
    for _ in range(60):
        time.sleep(.05)
        state=line_state()
        if args.cancel_echo and state=="standby":
            print("Back in standby")
            return
        if args.echo_once and state=="armed":
            pin=(RUNTIME/"code").read_text().strip()
            if pin.isascii() and pin.isdigit() and len(pin)==4:
                print("One call only. After the two tones enter",pin)
                print("Speak for three seconds after the high tone.")
                return
    raise SystemExit("No acknowledgement. Check --status before trying again.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--register-once", action="store_true", help="Register and release the idle line")
    mode.add_argument("--receive-test", action="store_true", help="Answer inbound calls for up to 15 minutes")
    mode.add_argument("--echo-once", action="store_true", help="One incoming DMR audio round trip")
    mode.add_argument("--status", action="store_true", help="Check the persistent line")
    mode.add_argument("--cancel-echo", action="store_true", help="Return to standby without unregistering")
    args = p.parse_args()
    if os.geteuid() != 0 or (not args.status and not sys.stdin.isatty()):
        p.error("Requires sudo from an interactive terminal")
    base = Path(__file__).resolve().parents[2]
    resource.setrlimit(resource.RLIMIT_CORE, (0,0))
    subprocess.run(["/usr/bin/sha256sum","--check","--quiet","SHA256SUMS"],cwd=base,check=True)
    program = base/"sip-arm64/subscriber"
    if program.stat().st_uid or program.stat().st_mode & 0o022:
        p.error("Requires a root-owned installation")
    if active():
        return control(args)
    if args.status or args.cancel_echo:
        raise SystemExit("No active persistent line")
    print("Use an idle Aussie Broadband line. Only the real SIP test will register.")
    if args.receive_test:
        print("Answers up to six incoming calls. 45 s per call, 15 min total. No RF or outbound.")
    if args.echo_once:
        print("Single inbound call. Enter the displayed code, then speak for three seconds after the high beep.")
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
    if args.echo_once:
        cmd += ["-p","MemorySwapMax=0","--working-directory="+str(base),
                "--setenv=PYTHONPATH="+str(base/"dashboard")+":"+str(base/"labs/sip"),
                "/usr/bin/python3","-B","-u",str(base/"labs/sip/echo.py"),"--receive-once"]
    else:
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
