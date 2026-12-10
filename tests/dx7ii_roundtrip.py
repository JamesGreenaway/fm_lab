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

    edit_checks = 0

    def parameter(group, *data, device=3):
        return bytes([0xf0, 0x43, 0x10 | device, group, *data, 0xf7])

    def expect_edit(label, actual, expected):
        global edit_checks
        assert len(actual) == len(expected), f"{label}: expected {len(expected)} replies, got {len(actual)}"
        for index, (got, want) in enumerate(zip(actual, expected)):
            if got != want:
                offset = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b),
                              min(len(got), len(want)))
                raise AssertionError(f"{label}: reply {index + 1}, frame offset {offset}, "
                                     f"expected {want[offset:offset + 1].hex() or 'EOF'}, "
                                     f"got {got[offset:offset + 1].hex() or 'EOF'}")
        edit_checks += 1

    # Field order and bit widths from Texed 21a92be, dx7-format/src/amem.ts.
    # A nonzero baseline catches both overwritten neighbours and stale bits.
    field_max = ([1] * 6 + [7] * 6 + [3, 1, 1, 3, 15, 15, 3, 7, 1, 15]
                 + [127] * 16 + [7] + [127] * 8 + [7, 1])
    assert len(field_max) == 49
    seed_aced = bytes(1 if limit == 1 else limit // 2 for limit in field_max)
    seed_voice = dump(126, b"LM  8973AE" + seed_aced) + voice
    for field, maximum in enumerate(field_max):
        value = 0 if maximum == 1 else maximum
        changed = bytearray(seed_aced)
        changed[field] = value
        edit = parameter(0x18, field, value)
        want = [dump(126, b"LM  8973AE" + changed), voice]
        expect_edit(f"ACED field {field}", run(seed_voice, edit + voice_request), want)
        if maximum < 127:
            invalid = parameter(0x18, field, maximum + 1)
            expect_edit(f"ACED field {field} rejects overflow",
                        run(seed_voice, edit + invalid + voice_request), want)

    # Compare representative packed AMEM bytes after using the actual voice
    # save path. The packed targets and values are from Texed's bit layout.
    for label, field, value, byte, before, after in (
        ("OP1 fractional scaling", 5, 1, 0, 0x01, 0x21),
        ("OP6 AM sensitivity", 6, 5, 1, 0x20, 0x25),
        ("pitch-bend range", 16, 9, 5, 0x08, 0x24),
        ("stepped bend", 17, 5, 6, 0x20, 0x25),
        ("portamento step", 21, 7, 7, 0x01, 0x0f),
        ("mod wheel pitch depth", 23, 63, 9, 0x05, 0x3f),
        ("FC1 as CS1", 48, 1, 34, 0x04, 0x0c),
    ):
        base_packed = bytearray(1120)
        base_packed[byte] = before
        packed = bytearray(base_packed)
        packed[byte] = after
        expect_edit(label, run(dump(6, base_packed) + bank, "enc 6 20",
                               parameter(0x18, field, value), "btn 9", "btn 9", request(6)),
                    [dump(6, packed)])

    # Texed performance.ts independently identifies fields 0, 1 and 2.
    # Other PCED labels here assert FM Lab's documented implementation
    # contract. They await a Yamaha before-and-after hardware capture.
    perf_fields = ((0, 1, "Dual mode"), (1, 7, "voice A"), (2, 36, "voice B"),
                   (3, 11, "tuning selection"), (4, 5, "tuning key"),
                   (5, 3, "tuned parts"), (6, 2, "dual detune"), (9, 2, "sustain routing"),
                   (11, 2, "sostenuto routing"), (13, 28, "transpose"),
                   (15, 62, "dual balance"), (16, 81, "performance volume"),
                   (17, 8, "CS1 assignment"), (18, 9, "CS2 assignment"),
                   (19, 5, "CS part routing"),
                   (20, 1, "pan mode"), (21, 82, "pan range"), (22, 1, "pan source"),
                   *((23 + stage, 71, f"pan rate {stage + 1}") for stage in range(4)),
                   *((27 + stage, 36, f"pan level {stage + 1}") for stage in range(4)),
                   (31, ord("A"), "name start"), (50, ord("Z"), "name end"))
    for field, value, label in perf_fields:
        changed = bytearray(performance)
        changed[field] = value
        expect_edit(f"PCED {label}", run(dump(126, edit_id + performance),
                    parameter(0x19, field, value) + request(126, edit_id)),
                    [dump(126, edit_id + changed)])

    # A tuning selection must change the active edit buffer, without altering
    # either of the two stored tables. Texed microtuning.ts defines the wire
    # table shape. The slot selector values are FM Lab's contract.
    for slot in (0, 1):
        setup = bytearray(performance)
        setup[5] = 1
        expect_edit(f"recall tuning slot {slot}", run(
            dump(126, tuning_ids[1] + tuning[1]) + dump(126, tuning_ids[2] + tuning[2]),
            dump(126, edit_id + setup), parameter(0x19, 3, 11 + slot),
            b"".join(request(126, identifier) for identifier in tuning_ids)),
            [dump(126, tuning_ids[0] + tuning[slot + 1]),
             dump(126, tuning_ids[1] + tuning[1]), dump(126, tuning_ids[2] + tuning[2])])

    # Every key in a 128-key, MSB/LSB-ordered table.
    for key in range(128):
        changed = bytearray(tuning[0])
        changed[key * 2:key * 2 + 2] = bytes([67, 125])
        expect_edit(f"tuning key {key}", run(dump(126, tuning_ids[0] + tuning[0]),
                    parameter(0x18, 126, key, 67, 125) + request(126, tuning_ids[0])),
                    [dump(126, tuning_ids[0] + changed)])

    # The protocol uses six records of 41 values (offset, then 40
    # key groups), each sent as two printable nibbles. Raw archive frames
    # corroborate the payload encoding, while edit selectors are FM Lab's contract.
    for op in range(6):
        for group in range(41):
            changed = bytearray(scaling)
            offset = 2 * (op * 41 + group)
            changed[offset:offset + 2] = b";<"  # $BC as two nibbles plus $30
            expect_edit(f"FKS operator {op}, group {group}", run(dump(126, scaling_id + scaling),
                        parameter(0x18, 127, op, group, 1, 60) + request(126, scaling_id)),
                        [dump(126, scaling_id + changed)])
    for op, group, hi, lo in ((6, 0, 0, 10), (0, 41, 0, 10), (0, 0, 2, 0)):
        expect_edit(f"reject FKS {op}/{group}/{hi}/{lo}", run(dump(126, scaling_id + scaling),
                    parameter(0x18, 127, op, group, hi, lo) + request(126, scaling_id)),
                    [dump(126, scaling_id + scaling)])

    # Archive system dumps establish the envelope and body size. The raw
    # offsets and live edit selectors here are FM Lab's contract.
    for address, offset, value, label in (
        (64, 0, 4, "transmit channel"), (65, 1, 1, "MIDI transmit enabled"),
        (66, 2, 5, "receive channel A"), (67, 3, 7, "receive channel B"),
        (68, 4, 1, "omni"), (69, 5, 11, "MIDI control A"),
        (71, 7, 13, "CS1 CC"), (72, 8, 14, "CS2 CC"), (73, 9, 2, "key parity"),
        (74, 10, 2, "program change transmit mode"), (75, 11, 1, "local control"),
        (76, 12, 1, "transmit memory half"),
        (78, 14, 7, "device number"),
        (64, 20, 65, "master tune"),
    ):
        changed = bytearray(system)
        changed[offset] = value
        group = 4 if label == "master tune" else 0x19
        device = value if label == "device number" else 3
        expect_edit(f"system {label}", run(dump(126, sys_id + system),
                    parameter(group, address, value) + request(126, sys_id, device)),
                    [dump(126, sys_id + changed, device)])

    # Yamaha TX802 MIDI spec §§1.4/2.2 defines Receive Block, and
    # the DX7s manual includes it in System Setup (p. 77 and Add-14).
    lower = parameter(0x19, 0x4d, 0)
    upper = parameter(0x19, 0x4d, 1)
    system_with_half = bytearray(system)
    system_with_half[13] = 1
    expect_edit("Receive Block updates System Setup",
                run(dump(126, sys_id + system), upper + request(126, sys_id)),
                [dump(126, sys_id + system_with_half)])
    expect_edit("invalid Receive Block leaves selection intact",
                run(dump(126, sys_id + system_with_half),
                    parameter(0x19, 0x4d, 2) + request(126, sys_id)),
                [dump(126, sys_id + system_with_half)])
    expect_edit("system receive memory half through bulk",
                run(dump(126, sys_id + system_with_half), request(126, sys_id)),
                [dump(126, sys_id + system_with_half)])

    changed_bank = bytearray(bank[6:-2])
    changed_bank[118:128] = b"UPPER BANK"
    upper_bank = dump(9, changed_bank)
    expect_edit("Receive Block survives idle time and repeated VMEM dumps",
                run(lower + bank, upper, *([b""] * 8), bank, upper_bank,
                    lower + request(9) + upper + request(9)),
                [bank, upper_bank])
    expect_edit("System Setup keeps receive and transmit halves independent",
                run(dump(126, sys_id + system), lower + bank, upper, *([b""] * 8),
                    bank, upper_bank, request(9),
                    parameter(0x19, 76, 1) + request(9), request(126, sys_id)),
                [bank, upper_bank,
                 dump(126, sys_id + system_with_half[:12] + bytes([1]) + system_with_half[13:])])
    expect_edit("bank selection is isolated by device without System Setup",
                run(lower + bank, upper + upper_bank, dump(9, bank[6:-2], device=4),
                    request(9) + request(9, device=4)),
                [upper_bank, dump(9, bank[6:-2], device=4)])

    print(f"{edit_checks} field-edit checks matched complete SysEx replies")

print("DX7II voice, bank, named data and RAM4 round trips passed")
