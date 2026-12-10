#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Run FM Lab checks and keep one log per case."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "build/test-logs"
EMU_REVISION = "056621b"
SCENARIOS = """
    algorithms operators bank panel spectrum levels edit home env focus fast corners
    global lfo fx effects scope play midi pitch depth alias bits mono srate
    controllers diagnostics
""".split()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", action="store_true", help="also build both JieLi firmware images")
    parser.add_argument("--emulator", type=Path, help="also build and run both images in the pinned FM-1 emulator checkout")
    parser.add_argument("--texed", type=Path, help="also compare SysEx against hash-pinned Texed fixtures")
    parser.add_argument("--only", nargs="+", help="run selected named host cases")
    args = parser.parse_args()
    os.chdir(ROOT)
    LOGS.mkdir(parents=True, exist_ok=True)
    cases = {name: ["sh", "tests/run_host.sh", f"tests/{name}.txt"] for name in SCENARIOS}
    cases.update({name: [sys.executable, f"tests/{name}.py"]
                  for name in ("dx7ii_receive", "dx7ii_roundtrip", "cpu1_deadlinecheck")})
    c_tests = {
        "flash": ("flash_test.c", []),
        "flash_gate": ("cpu1_flash_gate.c", ["-Ifirmware/hal"]),
        "cpu1_voices": ("cpu1_host.c", ["-Ifirmware/src", "-pthread", "-Wno-unused-function"]),
    }
    for name, (source, flags) in c_tests.items():
        binary = str(LOGS / name)
        cases[name] = ["sh", "-c", '"$@" && exec "$0"', binary, "cc", "-std=c11",
                       "-O2", "-Wall", "-Wextra", "-Werror", *flags, f"tests/{source}", "-o", binary]
    if args.only and (unknown := set(args.only) - cases.keys()):
        parser.error("unknown cases: " + ", ".join(sorted(unknown)))
    env = os.environ.copy()
    passed, failed = [], []

    def run(name, command, cwd=ROOT):
        log = LOGS / f"{name}.log"
        with log.open("w") as output:
            try:
                ok = subprocess.run(command, cwd=cwd, env=env, stdout=output,
                                    stderr=subprocess.STDOUT).returncode == 0
            except OSError as error:
                print(error, file=output)
                ok = False
        (passed if ok else failed).append(name)
        print(f"{'PASS' if ok else 'FAIL'} {name} ({log.relative_to(ROOT)})", flush=True)
        return ok

    for name in args.only or cases:
        run(name, cases[name])
    if args.texed:
        run("dx7ii-external-fixtures", [sys.executable, "tests/dx7ii_fixtures.py", args.texed.resolve()])
    if args.target or args.emulator:
        images = {}
        for mode, flags in (("single-core", ["--single-core"]), ("dual-core", [])):
            if run(f"build-{mode}", ["sh", "build.sh", *flags]):
                image = LOGS / f"fmlab-{mode}.fwsc"
                shutil.copyfile(ROOT / "build/fmlab.fwsc", image)
                images[mode] = image
        if args.emulator:
            emu = args.emulator.resolve()
            patch = ROOT / "tests/emulator/pi32v2.patch"
            verify = """set -e
test "$(git rev-parse --short=7 HEAD)" = "$1"
git apply --reverse --check "$2"
"""
            if run("emulator-checkout", ["sh", "-c", verify, "sh", EMU_REVISION, patch], emu):
                shutil.copyfile(ROOT / "tests/emulator/fmlab_smoke.rs",
                                emu / "emulator/core/examples/fmlab_smoke.rs")
                for mode, image in images.items():
                    run(f"emulator-{mode}", ["cargo", "run", "--release", "--locked",
                        "--manifest-path", "emulator/Cargo.toml", "--example", "fmlab_smoke",
                        "--", image], emu)
                if "dual-core" in images and run("emulator-bank-fixture",
                        [sys.executable, "tests/mksyx.py", LOGS]):
                    run("emulator-voice-count", ["cargo", "run", "--release", "--locked",
                        "--manifest-path", "emulator/Cargo.toml", "--example", "fmlab_smoke",
                        "--", ROOT / "build/fmlab.elf", LOGS / "bank.syx"], emu)
    print(f"{len(passed)} passed, {len(failed)} failed")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
