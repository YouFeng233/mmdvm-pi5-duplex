# Synthetic recording UI and pipeline evidence

These screenshots and browser-result.json come from the repository's local
recording-web-fixture.py and test-recording-browser.py. No modem, BrandMeister,
MQTT, actual user voice or production recording service was connected.
Displayed disk capacity/free values are fixed synthetic numbers, not host or
Pi metrics. IDs and timestamps are synthetic.

The browser actually decoded and played a 2.4-second, 8 kHz mono PCM WAV,
advanced its playback clock, and sought within it. This proves the browser
container format and playback path, not intelligible human speech or RF quality.

All 16 browser assertions passed. 76 ARM64 recording tests, 2 language-build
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
the timeout or acceptance threshold. Physical load/speech and NFS acceptance
remain pending.

![Synthetic recording configuration](recording-settings-synthetic.png)

![Synthetic desktop recording view](recordings-desktop-synthetic.png)
![Synthetic 800 by 480 recording view](recordings-800x480-synthetic.png)

See ../../recording-development.md for remaining work and exact acceptance
boundaries. This is not a production recorder release.
