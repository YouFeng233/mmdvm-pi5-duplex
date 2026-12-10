# Synthetic recording UI and pipeline evidence

These screenshots and browser-result.json come from the repository's local
recording-web-fixture.py and test-recording-browser.py. No modem, BrandMeister,
MQTT, actual user voice or production recording service was connected.
Displayed disk capacity/free values are fixed synthetic numbers, not host or
Pi metrics. IDs and timestamps are synthetic.

The browser actually decoded and played a 2.4-second, 8 kHz mono PCM WAV,
advanced its playback clock, and sought within it. This proves the browser
container format and playback path, not intelligible human speech or RF quality.

At the UI validation stage, all 26 browser assertions passed. 107 ARM64 recording tests, 2 language-build
tests, 17 HTTP tests and 30 power tests passed separately.
ARM64 user-mode QEMU cannot report PACKET_STATISTICS; its unknown counter was
not reported as zero drops.

The browser configuration backend is a synthetic in-memory controller. The
production manager and installer have separate transaction/file-lock tests with
simulated systemctl calls. A separate real non-root ARM64 process test checks
CAP_NET_RAW-only capture, denial of configuration writes/admin-control access,
and web-UID read-only RPC playback. Three real controller-process tests also
cover disconnected clients and accepted writes without replaying operations.

The latest full ARM64 kernel/systemd VM passed 41 guest checks and 5 host
checks: actual confirmed reboot, six restored services, recording index/WAV
hashes and configuration preserved, and controller NRestarts=0. This is a
synthetic source overlay with a NullController, not a released image or physical
Pi RF/speech acceptance. NFS queue reboot is explicitly not covered.

systemd-progress.json retains an earlier run that ended at 2.1 seconds
(35 of 40 expected voice bursts). Its cause is still unproven; the subsequent
two diagnostic runs recorded two complete 2.4-second segments, without relaxing
the timeout or acceptance threshold. Physical load/speech and ARM64 kernel NFS queue reboot acceptance
remain pending. The separate NFS report covers 62 native x86_64 kernel checks,
including automatic retry, actual supervisor SIGKILL and full recording Runtime;
it does not establish physical Pi RF acceptance.

![Synthetic recording configuration](recording-settings-synthetic.png)

![Synthetic NFS settings at 800 by 480](recording-settings-nfs-800x480-synthetic.png)

![Synthetic desktop recording view](recordings-desktop-synthetic.png)
![Synthetic 800 by 480 recording view](recordings-800x480-synthetic.png)

See ../../recording-development.md for remaining work and exact acceptance
boundaries. This is not a production recorder release.

The NFS settings UI checks default-off/empty source, explicit destination save,
disable with destination retained, paused/foreign/error/unknown states, and
archive-busy save protection. The small-screen settings fieldset needed
min-width:0 to keep its channel table from widening the page; the latest browser
measured a 785-pixel page in an 800-pixel viewport and font-weight 600 for the
NFS source input. The fixture watermark stays visible while scrolling. These
are synthetic UI states, not claims about actual NAS or DMR connectivity.

The ARM64 kernel NFS prerequisite report is separate:
nfs-arm64-kernel-probe.json passed 11 guest and 5 host checks, including real
NFSv4.1, directory fsync and non-root systemd namespace I/O. Netdata was masked
for this prerequisite probe; it does not prove the combined six-service archive
queue reboot requirement. See ../../nfs-kernel-validation.md.


The separate nfs-arm64-queue-reboot.json now passes 58 guest and 9 host checks:
real non-root recording, two pending SQLite entries through authenticated Web
kernel reboot, all six services including enabled Netdata restored, local
playback during NAS outage, automatic idempotent backfill, and independent
post-shutdown local/NAS byte verification. Exact deployed hashes are retained.
This is a synthetic ARM64 VM result, not physical Pi5 RF or intelligible speech.
See ../../nfs-reboot-validation.md for failures, resource counters and limits.
recording-power-regression.json records 168 passing regression tests separately.


recording-package-arm64.json records 10 offline package integration checks and
121 passing ARM64 recording/package regressions. The actual prepared application
includes the decoder, its complete corresponding sources/licenses, and matching
component installer/units. Rebuilding the included sources produces an identical
library, and the packaged library decodes the same synthetic WAV. A throwaway-key
bundle covers all payload hashes; decoder tampering is rejected. No production
key, service installation, update worker rollback or real RF acceptance is claimed.
See ../../recording-packaging.md.


recording-maintenance-arm64.json records 127 passing ARM64 recording/package
checks, a related 106-test group, and the one shell-CRLF failure followed by
a passing targeted recheck. The later 44-test worker recheck includes all 21
recorder coordinator checks and the sticky-directory cases. Actual signed
files, SQLite/WAV data, flock and Unix peer/FD checks are exercised; systemd
service lifecycle is simulated. A prepared loop clone's 13 frozen runtime files
were independently checked. This does not establish real systemd update or
physical RF acceptance. See ../../recording-maintenance.md.
