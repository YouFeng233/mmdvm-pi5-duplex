# Synthetic recording UI and pipeline evidence

These screenshots and browser-result.json come from the repository's local
recording-web-fixture.py and test-recording-browser.py. No modem, BrandMeister,
MQTT, actual user voice or production recording service was connected.
Displayed disk capacity/free values are fixed synthetic numbers, not host or
Pi metrics. IDs and timestamps are synthetic.

The browser actually decoded and played a 2.4-second, 8 kHz mono PCM WAV,
advanced its playback clock, and sought within it. This proves the browser
container format and playback path, not intelligible human speech or RF quality.

All ten browser assertions passed. 42 ARM64 recording tests, 2 language-build
tests, 16 existing HTTP tests and 26 existing power tests passed separately.
ARM64 user-mode QEMU cannot report PACKET_STATISTICS; its unknown counter was
not reported as zero drops.

![Synthetic desktop recording view](recordings-desktop-synthetic.png)
![Synthetic 800 by 480 recording view](recordings-800x480-synthetic.png)

See ../../recording-development.md for remaining work and exact acceptance
boundaries. This is not a production recorder release.
