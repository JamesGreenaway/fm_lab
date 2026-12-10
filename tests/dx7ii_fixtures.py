#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Compare FM Lab SysEx replies to hash-pinned external fixtures."""
import argparse
import hashlib
from itertools import zip_longest
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TEXED_TESTS = Path("texed-ts/packages/dx7-engine/src/__tests__/fixtures")
FACTORY = Path("patches/DX7IIFD_Factory")
TUNING = Path("patches/DX7II_Collections/12-op/TX7_Cassette_ADAPTED_DX7iiD_FD_by12op.syx")
FIXTURES = {
    FACTORY / "CART.SYX": "072f936163877118af2c883d43df2667cc9641a06771e54bec1edf1dda890409",
    FACTORY / "INTERNAL.SYX": "69171e479e4f9620656083a0424e2661f8cfeae4baf3ca3e8c4bd5d0870f050f",
    TUNING: "d728dcd9b5ad09a56a28cf2e1e67b07e06f0ed49747d32bc41bf75200c40adc5",
    TEXED_TESTS / "rom1a.syx": "91416e81d0fad931f6c7b5dc5bcfd7b7c48f5340b3753b7d3bf99f439fdd104d",
    TEXED_TESTS / "tx802-prg1.syx": "1a9baf25137917bf68a009917b8e6484f527e18f2163014398e90b5998a53349",
    TEXED_TESTS / "dx7ii-perf.syx": "4356f08f92fa4a6b1d9468d6d75e74b096e53e08f82b7e973eaf39f2e2fb855d",
}


def frames(data):
    return re.findall(rb"\xf0[^\xf0\xf7]*\xf7", data)


def request(fmt, name=b""):
    return bytes([0xf0, 0x43, 0x20, fmt]) + name + b"\xf7"


def replies(binary, stem, payload):
    source = stem.with_suffix(".input.syx")
    score = stem.with_suffix(".txt")
    reply = stem.with_name(stem.name + "-out.syx")
    source.write_bytes(payload)
    score.write_text(f"300 syx {source}\n600 end\n")
    reply.unlink(missing_ok=True)
    subprocess.run([binary, stem, score], cwd=ROOT, stdout=subprocess.DEVNULL, check=True)
    raw = reply.read_bytes() if reply.exists() else b""
    result = frames(raw)
    if b"".join(result) != raw:
        raise SystemExit(f"{stem.name}: reply stream contains bytes outside complete SysEx frames")
    return result


def check(binary, stem, label, payload, expected):
    actual = replies(binary, stem, payload)
    if len(actual) != len(expected):
        raise SystemExit(f"{label}: wanted {len(expected)} replies, got {len(actual)}")
    for (message, wanted), got in zip(expected, actual):
        if got != wanted:
            offset, a, b = next((i, a, b) for i, (a, b) in enumerate(zip_longest(wanted, got)) if a != b)
            raise SystemExit(f"{label} {message}: first mismatch at frame byte {offset}, "
                             f"expected {a!r}, got {b!r} ({len(wanted)} versus {len(got)} bytes)")
        print(f"{label} {message}: {len(wanted)} bytes match")
    return len(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("texed", type=Path, help="Texed checkout at 21a92be")
    args = parser.parse_args()
    inputs = {}
    for path, digest in FIXTURES.items():
        blob = (args.texed / path).read_bytes()
        if hashlib.sha256(blob).hexdigest() != digest:
            raise SystemExit(f"Fixture hash mismatch: {path}")
        inputs[path] = (blob, frames(blob))
    with tempfile.TemporaryDirectory(prefix="fmlab-fixtures-") as temp:
        work = Path(temp)
        binary = work / "fmlab"
        subprocess.run(["cc", "-O2", "-DDINGHY_HOST", "-Ifirmware/src", "-Ifirmware/gen",
                        "-o", binary, "firmware/src/fmlab.c"], cwd=ROOT, check=True)
        count = 0
        for filename in ("CART.SYX", "INTERNAL.SYX"):
            blob, original = inputs[FACTORY / filename]
            queries, expected = b"", []
            for bank in range(2):
                marker, scaling, amem, voice = original[bank * 4:bank * 4 + 4]
                queries += marker + request(126, b"LM  FKSYC ") + request(6) + request(9)
                expected.extend((f"half {bank + 1} {name}", frame) for name, frame in
                                (("FKS", scaling), ("AMEM", amem), ("VMEM", voice)))
            stem = work / filename
            count += check(binary, stem, filename, blob + queries + request(126, b"LM  8973PM"),
                           expected + [("PMEM", original[8])])
            count += check(binary, stem, f"{filename} restart", queries, expected)
        for filename, records in (
            ("rom1a.syx", [(0, "VMEM", request(9))]),
            ("tx802-prg1.syx", [(1, "AMEM", request(6)), (2, "VMEM", request(9))]),
            ("dx7ii-perf.syx", [(0, "PMEM", request(126, b"LM  8973PM"))]),
        ):
            blob, original = inputs[TEXED_TESTS / filename]
            queries = b"".join(query for _, _, query in records)
            expected = [(name, original[index]) for index, name, _ in records]
            stem = work / filename
            count += check(binary, stem, filename, blob + queries, expected)
            if filename != "dx7ii-perf.syx":
                count += check(binary, stem, f"{filename} restart", queries, expected)
        _, archive = inputs[TUNING]
        selected = {frame[6:16]: frame for frame in archive}
        ids = (b"LM  MCRYM\0", b"LM  MCRYM\1", b"LM  8973S ")
        payload = b"".join(selected[name] for name in ids)
        queries = b"".join(request(126, name) for name in ids)
        count += check(binary, work / "tuning", "12-op archive", payload + queries,
                       [(repr(name), selected[name]) for name in ids])
        print(f"{count} complete SysEx frames matched")


if __name__ == "__main__":
    main()
