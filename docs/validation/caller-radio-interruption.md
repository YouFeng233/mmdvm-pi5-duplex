# Caller display on radio interruption — 2026-12-08

A radio Host can stop or lose its modem while the MQTT broker and dashboard stay connected. Previously, active calls remained in the public snapshot until an end event or the five-minute stale-call timeout. Both browser views and OLED could consequently continue displaying a live caller.

The snapshot now finalizes both active slots as interrupted when Host is explicitly inactive, failed or deactivating, or modem state explicitly reports open=false. It preserves caller, target and history. Unknown health alone does not terminate a call. Connection recovery does not revive an old call; a new start event is required. This changes display bookkeeping only and sends no commands to the radio.

Validation:

- State regression covers both slots for each explicit fault, duration and history preservation, repeated snapshots without duplicate records, recovery without revival, and a new call on only one slot.
- The resulting state is rendered through the actual Pillow OLED frame function for 128x64 and 128x128 layouts. Each displays two LAST labels and no LIVE label while MQTT remains connected.
- Linux ARM64 full dashboard regression in mmdvm-dmr-caller-test:dev, project mounted read-only and network disabled: 83 tests in 22.295 seconds, 81 passed, 2 environment-dependent skips.
- git diff --check passes.

This change was subsequently deployed to the physical Pi during an idle interval. The first deployment check detected an active call and exited without changing files or restarting services. After waiting 15 seconds, the second check found the device idle and deployed the exact committed state module, with the previous source retained for rollback. All 10 state tests, including actual OLED rendering through Pillow, passed on the Pi before deployment.

Only dmr-dashboard.service was restarted. Host, Gateway, configuration controller and OLED invocation IDs remained unchanged. The API recovered modem readiness and BrandMeister connected state; previous visible history was preserved and the OLED continued sending data. Exact hashes and results are in [live evidence](caller-state-hotfix-live.json).

No physical modem disconnect or Host failure was induced; fault handling is covered by isolated state tests, not a live fault injection. The previous modem-journal hotfix remains installed. The immutable published Preview 11 image has not been changed.
