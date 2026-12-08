# Runtime modem diagnostics regression — 2026-12-08

The five-second health poll replaces MQTT modem state with current-invocation journal diagnostics. Previously, that parser accepted startup success but ignored the pinned Host modem watchdog reset and read-failure messages, so it could overwrite a newer MQTT `open:false` with stale readiness during an in-process reconnect.

The journal query and parser now include actual opening, closing, watchdog, read, firmware-discovery failure and completed-recovery messages from upstream Host e7757d2bc825287318c8ca51f6039ba92f21fc08. Readiness follows event order. Firmware discovery during reconnect is insufficient; `The modem is answering again` restores readiness. Current systemd invocation filtering, bounded journal output and passive detection remain in place; no UART is opened by this check.

Validation:

- Four focused diagnostics tests pass, including seven failure messages after startup, incomplete/completed recovery, another failure after recovery, missing evidence and subprocess timeout.
- Full Linux ARM64 suite in `mmdvm-dmr-caller-test:dev`: 80 tests, 78 passed, 2 environment-dependent skips (22.240 seconds). Network disabled and project mounted read-only.
- A preliminary Windows suite could not exercise Linux-only ownership and file-open flags (20 errors, 5 skips); Linux ARM64 is the applicable regression result.

The fault sequences use exact upstream log strings with mocked command output. This is parser regression evidence, not a physical unplug/reconnect test. The live Pi and immutable Preview 11 image have not been changed by this fix.

## Live validation correction

Live deployment exposed a missing command-output assumption in the first mocked tests: `journalctl --grep` with `--lines` implies reverse chronological order ([systemd manual](https://freedesktop.org/software/systemd/man/latest/journalctl.html)). The first deployment therefore reported initializing on a healthy board and automatically rolled back. An earlier attempt also rolled back while the Type=simple service was active but its socket was not ready. Neither attempt restarted radio, dashboard or OLED units.

The command now explicitly requests `--reverse`, and the parser replays those entries oldest to newest. The regression command mock returns the same newest-first output, and the deployment waits for the control socket to become ready. See the adjacent live hotfix JSON for final deployment evidence.

Final corrected Linux ARM64 regression: 80 tests in 22.154 seconds, 78 passed and 2 environment-dependent skips. The exact four focused tests also passed on the physical Pi before installation. Final RPC and public-state checks report modem ready and BrandMeister connected; Host, Gateway, dashboard and OLED invocation IDs remain unchanged. Only the configuration controller was restarted. No physical disconnect was induced and no cryptographic settings or native binaries were changed. The published Preview 11 image remains immutable; this correction is on main and the existing Pi.
