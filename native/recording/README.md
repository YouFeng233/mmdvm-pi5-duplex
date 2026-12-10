# Optional offline recording decoder

This project's new recording adapter and signaling/segmentation modules are
GPL-2.0-or-later; the license text is in GPL-2.0.txt. The mbelib subset is
unmodified ISC source in vendor/mbelib, with original COPYRIGHT and README
retained. The separate AMBE FEC source is MIT, see vendor/radiofoundry-ambe.
Per-file original notices remain authoritative.

The fixed mbelib commit is 9a04ed5c78176a9965f3d43f7aa1b1f5330e771f.
Only AMBE+2 2450 decoder dependencies are included. This subset has no
speech encoder, tone extension, encryption operation or hardware interface.

The test-only independent interleave/LC/EMB references use the project's
already-pinned MMDVM-Host e7757d2 source, GPL-2.0-or-later. Synthetic fixtures
include source hashes, not actual radio calls.

The optional recorder uses this component only when recording is explicitly
enabled. Building the shared library does not install it, enable a channel,
capture packets or update either radio core. The offline helper
scripts/generate-recording-test-audio.py builds and checks 120 synthetic vectors
and a 2.4-second PCM WAV in a new directory. See docs/recording-development.md
for acceptance limits.
