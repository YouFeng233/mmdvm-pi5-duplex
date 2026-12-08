#!/usr/bin/env python3
"""Read-only update readiness report. Never installs, downloads, or restarts anything."""
import sys
sys.dont_write_bytecode = True

import argparse
import json
import platform
import re
import shutil
import subprocess
from pathlib import Path

PRESERVE = (
    '/etc/mmdvm-dmr', '/etc/dmr-dashboard', '/var/lib/dmr-dashboard',
    '/etc/NetworkManager/system-connections', '/etc/cloudflared',
    '/var/lib/tailscale', '/var/lib/mmdvm-dmr/privacy',
)


def application_update_plan(root):
    """Read installed runtime/trust only; never imply systemd or install readiness."""
    result = {'implemented': False, 'runtime_ready': False, 'trust_ready': False,
              'channel_ready': False, 'service_readiness_checked': False,
              'can_install': None, 'status_page': '/settings/updates',
              'status': 'runtime_not_installed', 'requires': 'factory_image_with_independent_updater'}
    marker = root/'usr/lib/dmr-updater/runtime.json'
    if not marker.exists() and not marker.is_symlink():
        return result
    # Import our installed/source verifier, never Python from the inspected root.
    source = Path(__file__).resolve().parents[1]/'dashboard'
    if source.is_dir():
        sys.path.insert(0, str(source))
    elif Path('/opt/dmr-dashboard/dmr_dashboard/update_admin.py').is_file():
        sys.path.insert(0, '/opt/dmr-dashboard')
    try:
        from dmr_dashboard.update_admin import runtime_ready
        from dmr_dashboard.update_bundle import _load_trust
        from dmr_dashboard.update_channel import load_channel
    except ImportError:
        result.update(implemented=None, status='verifier_unavailable', requires='check_web_update_status')
        return result
    if not runtime_ready(root):
        result.update(implemented=None, status='runtime_invalid_or_unreadable', requires='repair_independent_updater_from_trusted_image')
        return result
    result.update(implemented=True, runtime_ready=True, status='runtime_verified',
                  requires='check_web_update_status')
    try:
        _load_trust(root)
        result['trust_ready'] = True
    except (OSError, ValueError):
        pass
    try:
        load_channel(root)
        result['channel_ready'] = True
    except (OSError, ValueError):
        pass
    return result


def plan(root=Path('/'), architecture=None, simulate_packages=False):
    root = Path(root).resolve()
    def path(name): return root / name.lstrip('/')
    if not path('/etc/dmr-headless-image').is_file():
        raise ValueError('Not a DMR Desk image; no update performed')
    manifest = json.loads(path('/etc/dmr-image.json').read_text())
    if not isinstance(manifest, dict):
        raise ValueError('Invalid image manifest')
    application = path('/opt/dmr-dashboard/dmr_dashboard/__init__.py').read_text()
    version = re.search(r'__version__\s*=\s*"([^"\n]+)"', application)
    architecture = architecture or platform.machine()
    pending = path('/etc/mmdvm-dmr/.RFPrivacy.pending')
    blockers = []
    if architecture not in ('aarch64', 'arm64'):
        blockers.append('arm64_required')
    if pending.exists() or pending.is_symlink():
        blockers.append('privacy_transaction_needs_recovery')
    usage = shutil.disk_usage(root)
    report = {
        'schema': 1, 'read_only': True, 'update_applied': False,
        'image_revision': manifest.get('revision'),
        'application_version': version[1] if version else None,
        'architecture': architecture, 'root_free_bytes': usage.free,
        'configuration_presence': {name: path(name).exists() for name in PRESERVE},
        'preserve_paths': list(PRESERVE),
        'nonrollback_state': ['/var/lib/mmdvm-dmr/privacy'],
        'blockers': blockers,
        'application_update': application_update_plan(root),
        'system_update': {'applied': False, 'kernel_reboot': 'separate_maintenance_action'},
        'image_update': {'online_replacement_implemented': False, 'requires': 'dedicated_ab_boot_root_and_persistent_data_layout'},
    }
    if simulate_packages:
        if root != Path('/'):
            raise ValueError('APT simulation is allowed only against the real root')
        try:
            result = subprocess.run(['apt-get', '-s', '-o', 'Debug::NoLocking=1', 'full-upgrade'],
                                    capture_output=True, text=True, timeout=30, check=True)
        except (OSError, subprocess.SubprocessError):
            report['apt_simulation'] = {'available': False, 'metadata_refreshed': False}
            blockers.append('apt_simulation_unavailable')
        else:
            changes = []
            for line in result.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0] in ('Inst', 'Remv'):
                    changes.append({'action': parts[0], 'package': parts[1]})
            report['apt_simulation'] = {'available': True, 'metadata_refreshed': False, 'changes': changes}
            if any(item['action'] == 'Remv' for item in changes):
                blockers.append('package_removals_need_review')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('/'), help='Read-only fixture root')
    parser.add_argument('--simulate-packages', action='store_true', help='APT simulation using existing cache; no network refresh')
    args = parser.parse_args()
    try:
        report = plan(args.root, simulate_packages=args.simulate_packages)
    except (OSError, ValueError) as exc:
        parser.exit(1, 'Update readiness could not be read; no update performed.\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
