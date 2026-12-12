#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Only the optional private-loopback recorder gets CAP_NET_RAW.
set -eu
base=$(CDPATH='' cd -- "$(dirname "$0")/../.." && pwd -P)
[ "$(id -u)" = 0 ]
case "${1:-standard}" in
  standard|dual|faults|private|standby|service|profile|credentials|guard|switch|linked|inbound|capture) suite=${1:-standard} ;;
  *) echo 'Use standard, dual, private, standby, service, profile, credentials, guard, switch, linked, inbound, capture or faults' >&2; exit 2 ;;
esac
cap=
families="AF_INET AF_UNIX AF_NETLINK"
if [ "$suite" = capture ]; then
    cap=CAP_NET_RAW
    families="$families AF_PACKET"
fi
set --
if [ "$suite" = guard ]; then
    set -- -p 'SetCredential=sip-route-v1:local-v1\n'
fi
if [ "$suite" = credentials ]; then
    # Synthetic only. No reading of the installed SIP account, radio ID or book.
    [ -s /var/lib/systemd/credential.secret ]
    seal_fixture() {
        printf '%s\n' "$2" | systemd-creds encrypt --with-key=host --name="$1" - - | tr -d '\n'
    }
    line=$(seal_fixture sip-line 'profile-v1
isolated-test-fixture
127.0.0.1
15066
udp
radio
line-auth
voice.invalid')
    route=$(seal_fixture sip-route-v1 local-v1)
    policy=$(seal_fixture sip-policy presets-v1)
    config=$(seal_fixture bridge.json '{"station":1000999,"members":[1000021,1000999],"host":62034,"bridge":62032,"gateway":62031}')
    book=$(seal_fixture sip-presets-v1.json '{"16000001":"0491570006"}')
    set -- -p RuntimeDirectory=dmr-sip-test-credentials -p RuntimeDirectoryMode=0700 \
        -p "SetCredentialEncrypted=sip-line:$line" -p "SetCredentialEncrypted=sip-route-v1:$route" \
        -p "SetCredentialEncrypted=sip-policy:$policy" -p "SetCredentialEncrypted=bridge.json:$config" \
        -p "SetCredentialEncrypted=sip-presets-v1.json:$book"
fi
exec systemd-run "$@" --wait --collect --pipe --quiet --unit=dmr-sip-selftest \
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
  if [ "$SIP_SUITE" = linked ] || [ "$SIP_SUITE" = inbound ]; then
      python3 -B -u labs/sip/test_voice_link.py
      exec python3 -B -u labs/sip/check_service.py "--$SIP_SUITE"
  fi
  if [ "$SIP_SUITE" = switch ]; then
      python3 -B -u labs/sip/test_switch.py
      exec python3 -B -u labs/sip/check_switch.py
  fi
  if [ "$SIP_SUITE" = guard ]; then
      python3 -B -u labs/sip/test_guard.py
      exec python3 -B -u labs/sip/check_guard.py
  fi
  if [ "$SIP_SUITE" = credentials ]; then
      python3 -B -u labs/sip/test_credentials.py
      python3 -B -u labs/sip/test_service.py
      exec python3 -B -u labs/sip/check_service.py --credentials
  fi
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
