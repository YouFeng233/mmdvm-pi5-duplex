#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Root invokes only the systemd launcher. All test code is unprivileged.
set -eu
base=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd -P)
[ "$(id -u)" = 0 ]
exec systemd-run --wait --collect --pipe --quiet --unit=dmr-sip-selftest \
  -p DynamicUser=yes -p PrivateNetwork=yes -p PrivateDevices=yes \
  -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes \
  -p NoNewPrivileges=yes -p CapabilityBoundingSet= -p LimitCORE=0 \
  -p TemporaryFileSystem=/etc/mmdvm-dmr:ro,nosuid,noexec,nodev -p RuntimeMaxSec=200 -p Nice=10 \
  -p MemoryMax=220M -p TasksMax=96 -p RestrictAddressFamilies="AF_INET AF_UNIX AF_NETLINK" \
  --working-directory="$base" --setenv="PYTHONPATH=$base/dashboard:$base/labs/sip" \
  /bin/sh -ec 'sha256sum --check --quiet SHA256SUMS
  python3 -B -u labs/sip/test_policy.py
  python3 -B -u labs/sip/registration.py
  python3 -B -u labs/sip/test_menu.py
  python3 -B -u labs/sip/test_echo.py
  python3 -B -u labs/sip/test_line.py
  python3 -B -u labs/sip/test_profile.py
  python3 -B -u labs/sip/test_pickup.py
  python3 -B -u labs/sip/duplex.py'
