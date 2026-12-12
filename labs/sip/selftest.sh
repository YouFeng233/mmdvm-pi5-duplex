#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Only the optional private-loopback recorder gets CAP_NET_RAW.
set -eu
base=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd -P)
[ "$(id -u)" = 0 ]
case "${1:-standard}" in
  standard|dual|faults|private|standby|service|profile|capture) suite=${1:-standard} ;;
  *) echo 'Use standard, dual, private, standby, service, profile, capture or faults' >&2; exit 2 ;;
esac
cap=
families="AF_INET AF_UNIX AF_NETLINK"
if [ "$suite" = capture ]; then
    cap=CAP_NET_RAW
    families="$families AF_PACKET"
fi
exec systemd-run --wait --collect --pipe --quiet --unit=dmr-sip-selftest \
  -p DynamicUser=yes -p PrivateNetwork=yes -p PrivateDevices=yes \
  -p ProtectSystem=strict -p ProtectHome=yes -p PrivateTmp=yes \
  -p NoNewPrivileges=yes -p CapabilityBoundingSet="$cap" -p AmbientCapabilities="$cap" -p LimitCORE=0 \
  -p TemporaryFileSystem=/etc/mmdvm-dmr:ro,nosuid,noexec,nodev -p InaccessiblePaths=-/etc/credstore.encrypted -p RuntimeMaxSec=240 -p Nice=10 \
  -p MemoryMax=220M -p TasksMax=96 -p RestrictAddressFamilies="$families" \
  --setenv="SIP_SUITE=$suite" --working-directory="$base" --setenv="PYTHONPATH=$base/dashboard:$base/labs/sip" \
  /bin/sh -ec 'sha256sum --check --quiet SHA256SUMS
  if [ "$SIP_SUITE" = capture ]; then
      exec python3 -B -u labs/sip/check_capture.py
  fi
  python3 -B -u labs/sip/test_policy.py
  python3 -B -u labs/sip/test_pickup.py
  python3 -B -u labs/sip/test_link.py
  if [ "$SIP_SUITE" = profile ]; then
      python3 -B -u labs/sip/test_profile.py
      python3 -B -u labs/sip/check_profile_tcp.py
      exec python3 -B -u labs/sip/check_profile_bridge.py
  fi
  if [ "$SIP_SUITE" = service ]; then
      python3 -B -u labs/sip/test_service.py
      exec python3 -B -u labs/sip/check_service.py
  fi
  if [ "$SIP_SUITE" = standby ]; then
      python3 -B -u labs/sip/test_line.py
      exec python3 -B -u labs/sip/check_standby.py
  fi
  if [ "$SIP_SUITE" = private ]; then
      exec python3 -B -u labs/sip/check_pickup.py
  fi
  if [ "$SIP_SUITE" = faults ]; then
      python3 -B -u labs/sip/check_controls.py
      exec python3 -B -u labs/sip/check_faults.py
  fi
  if [ "$SIP_SUITE" = dual ]; then
      python3 -B -u labs/sip/check_race.py
      python3 -B -u labs/sip/check_contention.py
      exec python3 -B -u labs/sip/check_combined.py
  fi
  python3 -B -u labs/sip/registration.py
  python3 -B -u labs/sip/test_menu.py
  python3 -B -u labs/sip/test_echo.py
  python3 -B -u labs/sip/test_line.py
  python3 -B -u labs/sip/test_profile.py
  python3 -B -u labs/sip/duplex.py'
