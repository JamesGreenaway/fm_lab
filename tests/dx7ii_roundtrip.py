#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Check paired SysEx import and export through FM Lab's host instrument."""
from pathlib import Path
import subprocess
import tempfile

from mksyx import bulk, checksum, one_voice, single, test_bank


def dump(fmt, body, device=3):
    return bytes([240, 67, device, fmt, len(body) >> 7, len(body) & 127]) + body + bytes([checksum(body), 247])


def request(fmt, name=b"", device=3):
    return bytes([240, 67, 32 + device, fmt]) + name + bytes([247])


def frames(data):
    return [part + bytes([247]) for part in data.split(bytes([247])) if part]


root = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)
    binary = work / "fmlab"
    subprocess.run(
        ["cc", "-O2", "-DDINGHY_HOST", "-Ifirmware/src", "-Ifirmware/gen",
         "-o", str(binary), "firmware/src/fmlab.c"],
        cwd=root, check=True,
    )
    out = work / "run"
    reply = work / "run-out.syx"

    def run(*inputs):
        script = work / "script.txt"
        steps = []
        for i, payload in enumerate(inputs):
            at = 300 * (i + 1)
            if isinstance(payload, str):
                steps.append(f"{at} {payload}")
            else:
                src = work / f"in-{i}.syx"
                src.write_bytes(payload)
                steps.append(f"{at} syx {src}")
        steps.append(f"{300 * (len(inputs) + 1)} end")
        script.write_text("\n".join(steps) + "\n")
        reply.unlink(missing_ok=True)
        subprocess.run([binary, out, script], cwd=root, stdout=subprocess.DEVNULL, check=True)
        return frames(reply.read_bytes()) if reply.exists() else []

    amem = bytearray(1120)
    for slot in range(32):
        amem[35 * slot + 5] = (slot % 13) * 4
        amem[35 * slot + 9] = slot * 3
        amem[35 * slot + 25] = slot  # Uninterpreted bytes must also survive.
    bank = bulk(test_bank())
    bank = dump(9, bank[6:-2])
    bank_request = request(6) + request(9)
    pair = [dump(6, amem), bank]
    assert run(b"".join(pair), bank_request) == pair
    assert run(bank_request) == pair     # A fresh process reloads flash from the bank file.
    named = dump(126, b"LM  8973AM" + amem)
    assert run(named + bank, request(126, b"LM  8973AM") + request(9)) == [named, bank]

    aced = bytearray(49)
    aced[6], aced[13], aced[16], aced[23], aced[47] = 7, 1, 9, 75, 4
    additional = dump(126, b"LM  8973AE" + aced)
    voice = dump(0, single(one_voice())[6:-2])
    voice_request = request(126, b"LM  8973AE") + request(0)
    assert run(voice, additional, voice_request) == [additional, voice]
    assert run(additional + voice, voice_request) == [additional, voice]
    assert run(additional + voice, "btn 9", "btn 9", voice_request) == [additional, voice]
    assert run("enc 6 20", voice_request) == [additional, voice]
    changed = bytearray(voice[6:-2])
    changed[134] = 11
    live_edit = bytes([240, 67, 19, 1, 6, 11, 247])
    assert run(additional + voice, live_edit, voice_request) == [additional, dump(0, changed)]

    default = bytearray(49)
    default[13], default[16], default[33], default[37] = 1, 2, 50, 50
    default_reply = dump(126, b"LM  8973AE" + default)
    damaged = additional[:-2] + bytes([additional[-2] ^ 1, 247])
    assert run(additional + damaged + voice, voice_request) == [default_reply, voice]
    foreign_voice = dump(0, voice[6:-2], device=4)
    assert run(additional + foreign_voice, voice_request) == [default_reply, voice]
    assert run(additional, b"", b"", b"", b"", b"", b"", b"", voice, voice_request) == [default_reply, voice]

    # Older FM Lab banks used the spare bits for operator waves. Re-export
    # canonical DX7 bytes while preserving the two key-scaling curves.
    legacy = bytearray(bank[6:-2])
    for slot in range(32):
        for op in range(6):
            legacy[128 * slot + 17 * op + 11] |= ((slot + op) % 7 + 1) << 4
    assert run(dump(9, legacy), request(9)) == [bank]

    # Named edit buffers and both internal tuning slots are independent.
    performance = bytearray(51)
    performance[41:] = b"SUITE EDIT"
    edit_id = b"LM  8973PE"
    sys_id = b"LM  8973S "
    system = bytearray(85)
    system[14], system[15] = 3, 1
    pmem_id = b"LM  8973PM"
    tuning_ids = (b"LM  MCRYE ", b"LM  MCRYM\0", b"LM  MCRYM\1")
    scaling_id = b"LM  FKSYE "
    tuning = [bytes([10 + slot, 0]) * 128 for slot in range(3)]
    scaling = bytes(range(48, 64)) * 30 + bytes(range(48, 60))
    records = [
        (edit_id, performance),
        (pmem_id, bytes(32 * 51)),
        (sys_id, system),
        *zip(tuning_ids, tuning),
        (scaling_id, scaling),
    ]
    payloads = [dump(126, identifier + content) for identifier, content in records]
    requests = b"".join(request(126, identifier) for identifier, _ in records)
    assert run(*payloads, requests) == payloads

    def invalidate_checksum(frame):
        return frame[:-2] + bytes([frame[-2] ^ 1, 247])

    # Reject a malformed record without replacing the previously accepted data.
    first_tune = dump(126, tuning_ids[1] + tuning[1])
    wrong_slot = dump(126, b"LM  MCRYM\2" + tuning[2])
    invalid_scaling = dump(126, scaling_id + bytes(492))
    invalid_tune = invalidate_checksum(dump(126, tuning_ids[1] + tuning[2]))
    assert run(first_tune, dump(126, scaling_id + scaling), wrong_slot,
               invalid_tune, invalid_scaling,
               request(126, tuning_ids[1]) + request(126, b"LM  MCRYM\2")
               + request(126, scaling_id)) == [first_tune, dump(126, scaling_id + scaling)]

    # RAM4 frames carry length and checksum per record, not per frame.
    def cartridge(identifier, content):
        return bytes([240, 67, 3, 126]) + b"".join(
            dump(126, identifier + row)[4:-1] for row in content
        ) + bytes([247])

    cart_tune = b"LM  MCRYC "
    cart_scale = b"LM  FKSYC "
    cart_tunings = cartridge(cart_tune, [bytes([row, 1]) * 128 for row in range(63)])
    cart_scalings = cartridge(cart_scale, [bytes([48 + row % 16, 63]) * 246 for row in range(32)])
    cart_requests = request(126, cart_tune) + request(126, cart_scale)
    assert run(cart_tunings, cart_scalings, cart_requests) == [cart_tunings, cart_scalings]
    assert run(cart_requests) == [cart_tunings, cart_scalings]
    assert run(invalidate_checksum(cart_tunings), cart_requests) == [cart_tunings, cart_scalings]
    protect = bytes([240, 67, 19, 25, 83, 2, 247])
    replacement = cartridge(cart_tune, [bytes(256)] * 63)
    assert run(protect, replacement, cart_requests) == [cart_tunings, cart_scalings]

print("DX7II voice, bank, named data and RAM4 round trips passed")
