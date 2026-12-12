#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Stage only the fixed lab inventory. No accounts, contacts, live units or auto-start."""
import argparse
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [
    "scripts/test-rf-forwarding.py",
    *("dashboard/dmr_dashboard/"+f for f in
      ("__init__.py", "fan.py", "recording_dmr.py", "recording_audio.py", "maintenance.py", "settings.py", "sip_panel.py", "sip_plan.py", "sip_route.py", "recording_capture.py", "recording_segments.py", "recording_config.py", "update_bundle.py")),
    *("labs/sip/"+f for f in ("linked-trial.conf", "linked-lock.tmpfiles", "linked-guard.conf", "linked-line.conf", "linked-presets.conf", "check_linked_units.py",
                             "trial_report.py", "voice_link.py", "linked_line.py", "linked_guard.py", "test_voice_link.py", "check_linked.py",
                             "route_guard.py", "route_switch.py", "check_guard_unit.py", "check_switch.py", "test_switch.py", "dmr-route-guard.service", "check_guard.py", "test_guard.py",
                             "bridge.py", "air_frames.py", "bridge_service.py", "check_service.py", "service_credentials.py", "test_credentials.py", "check_profile_bridge.py", "check_profile_tcp.py", "check_capture.py", "test_service.py", "call_engine.py", "check_controls.py", "check_faults.py", "test_link.py", "duplex.py", "media.py", "peers.py",
                             "radio.py", "registration.py", "test_menu.py", "selftest.sh",
                             "test_policy.py", "presets.py", "receive.py", "subscriber.py", "echo.py", "test_echo.py",
                             "line.py", "standby_calls.py", "check_standby.py", "test_line.py", "dmr-sip-line.service", "pickup.py", "local_path.py",
                             "test_pickup.py", "check_pickup.py", "check_combined.py",
                             "check_slot.py", "check_contention.py", "check_race.py", "test_profile.py",
                             "dmr-sip-switch.service")),
]
NATIVE = ("subscriber", "sip-peer", "templates", "pty.so", "air.so", "libdmr-audio.so")


def stage(native, out):
    files = {}
    for name in SOURCES:
        src = ROOT/name
        if src.is_symlink():
            raise ValueError(name)
        files[name] = src.read_bytes().replace(b"\r\n",b"\n")
    for name in NATIVE:
        src = native/name
        if src.is_symlink() or not src.is_file() or src.stat().st_size>16*1024**2:
            raise ValueError(name)
        data = src.read_bytes()
        if not data.startswith(b"\x7fELF\x02\x01") or data[18:20]!=b"\xb7\0":
            raise ValueError("Expected ARM64 Linux ELF: "+name)
        files["sip-arm64/"+name] = data
    files["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name,data in sorted(files.items())
    ).encode()
    out.mkdir(parents=True, mode=0o755, exist_ok=False)
    for name,data in files.items():
        dest = out/name
        dest.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
        dest.write_bytes(data)
        dest.chmod(0o755 if name.endswith(".sh") or name.startswith("sip-arm64/") else 0o644)
    print("Self-test staged, no services enabled", hashlib.sha256(files["SHA256SUMS"]).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    stage(args.native, args.out)
