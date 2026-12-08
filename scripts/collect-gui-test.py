"""Collect an isolated QEMU GUI test record and PNGs from its serial log."""
import argparse
import base64
import hashlib
import json
import re
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("serial", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument("--qemu-exit", required=True, type=int)
parser.add_argument("--prefix", default="preview-5")
args = parser.parse_args()
serial = args.serial.read_text(encoding="utf-8", errors="replace")
records = re.findall(r"DMR_GUI_SELFTEST=(\{[^\r\n]+\})", serial)
if not records:
    raise SystemExit("No completed GUI record in serial log")
result = json.loads(records[-1])
result["qemu_exit_code"] = args.qemu_exit
result["shutdown_verified"] = args.qemu_exit == 0 and "reboot: Power down" in serial and "Kernel panic" not in serial
args.output.mkdir(parents=True, exist_ok=True)
chunks = {}
for name, index, data in re.findall(r"DMR_GUI_PNG=([a-z0-9-]+):(\d+):([A-Za-z0-9+/=]+)", serial):
    chunks.setdefault(name, {})[int(index)] = data
collection_errors = []
written_images = []
for name, parts in chunks.items():
    assert sorted(parts) == list(range(len(parts))), name
    data = base64.b64decode("".join(parts[i] for i in range(len(parts))), validate=True)
    expected = result.get("details", {}).get(name)
    if expected is None:
        collection_errors.append("Missing image metadata: " + name)
        continue
    assert len(data) == expected["bytes"] and hashlib.sha256(data).hexdigest() == expected["sha256"], name
    (args.output / (args.prefix + "-" + name + ".png")).write_bytes(data)
    written_images.append(name)
if collection_errors:
    result["passed"] = False
    result.setdefault("checks", {})["image_evidence_complete"] = False
    result.setdefault("details", {})["collection_errors"] = collection_errors
(args.output / "gui-cold-boot-verification.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
print(json.dumps({"passed":result["passed"],"checks":len(result["checks"]),"failed":[k for k,v in result["checks"].items() if not v],"shutdown_verified":result["shutdown_verified"],"pngs":written_images}, ensure_ascii=False))
if not result["passed"] or not result["shutdown_verified"]:
    raise SystemExit(1)
