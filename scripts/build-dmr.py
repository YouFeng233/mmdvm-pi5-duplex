#!/usr/bin/env python3
"""Build pinned DMR sources for the current Linux architecture."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import tempfile


def build(output, jobs):
    project = Path(__file__).resolve().parents[1]
    lock = json.loads((project / "upstream.lock.json").read_text())
    patch = project / "patches/host-dmr-only.patch"
    output.mkdir(parents=True, exist_ok=True)
    include_flags = shlex.split(os.environ.get("CPPFLAGS", ""))
    include_flags += shlex.split(subprocess.check_output(
        ["pkg-config", "--cflags", "libmosquitto"], text=True))
    library_flags = shlex.split(subprocess.check_output(
        ["pkg-config", "--libs", "libmosquitto"], text=True))
    compiler = shlex.split(os.environ.get("CXX", "c++"))
    subprocess.run(compiler + include_flags + ["-std=c++17", "-x", "c++",
                   "-fsyntax-only", "-"], input="#include <nlohmann/json.hpp>\n",
                   text=True, check=True)
    flags = ["-O2", "-g", "-Wall", "-std=c++17", "-pthread", "-MMD", "-MD"]
    flags += include_flags
    libraries = library_flags + ["-lpthread", "-lutil"]
    result = {"architecture": platform.machine(), "projects": {},
              "host_patch_sha256": hashlib.sha256(patch.read_bytes()).hexdigest()}
    with tempfile.TemporaryDirectory(prefix=".dmr-build-", dir=output.parent) as temporary:
        for name, source in lock.items():
            checkout = Path(temporary) / name
            log_path = output / (name + "-build.log")
            print("Building " + name + " at " + source["commit"], flush=True)
            with log_path.open("w") as log:
                commands = [
                    ["git", "init", "-q", str(checkout)],
                    ["git", "-C", str(checkout), "fetch", "--depth=1",
                     source["repository"], source["commit"]],
                    ["git", "-C", str(checkout), "checkout", "--detach", "FETCH_HEAD"],
                ]
                for command in commands:
                    subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
                actual = subprocess.check_output(
                    ["git", "-C", str(checkout), "rev-parse", "HEAD"], text=True).strip()
                if actual != source["commit"]:
                    raise RuntimeError("Fetched revision differs from upstream.lock.json")
                if name == "host":
                    subprocess.run(["git", "-C", str(checkout), "apply", "--check", str(patch)],
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
                    subprocess.run(["git", "-C", str(checkout), "apply", str(patch)],
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
                command = ["make", "-j" + str(jobs), "CXX=" + shlex.join(compiler),
                           "CFLAGS=" + shlex.join(flags), "LIBS=" + shlex.join(libraries)]
                subprocess.run(command, cwd=checkout, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
            binary = output / source["binary"]
            shutil.copy2(checkout / source["binary"], binary)
            version = subprocess.check_output([str(binary), "--version"],
                                             text=True, stderr=subprocess.STDOUT).strip()
            result["projects"][name] = dict(source, version=version,
                sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
            print(version, flush=True)
    (output / "build-result.json").write_text(json.dumps(result, indent=2) + "\n")
    print("Build outputs saved in " + str(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).resolve().parents[1] / "build/dmr")
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    arguments = parser.parse_args()
    if arguments.jobs < 1:
        parser.error("--jobs must be at least 1")
    try:
        build(arguments.output.resolve(), arguments.jobs)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, str(error) + "\nSee build logs in " + str(arguments.output) + "\n")
