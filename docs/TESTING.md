# FM Lab firmware testing

Run from the repository root on Linux with a C compiler, Python 3 and Pillow.

```sh
python3 tests/run_suite.py
python3 tests/run_suite.py --only dx7ii_receive dx7ii_roundtrip controllers cpu1_voices
```

The runner continues after a failure, exits nonzero if any case failed and writes a separate
log for each case in `build/test-logs`. The scripted panel tests also leave images, audio
and MIDI event logs in `build/host`.

| Area | Automated coverage |
| --- | --- |
| Yamaha voice and bank SysEx | Single voices, 32-voice banks, ACED/AMEM pairing, both arrival orders, a timeout, device isolation, checksums, persistence across host restart, canonical re-export of legacy operator waveform bits |
| Named DX7II SysEx | Performance edit and memory, system setup, tuning edit and two independent tuning memories, fractional scaling, rejection of an invalid tuning slot or scaling data without replacing the good copy |
| RAM4 SysEx | Complete tuning and fractional-scaling cartridge dumps, byte-for-byte readback, simulated persistence across restart, checksum rejection and write protection |
| USB receive framing | Paired Yamaha messages, receive queue ordering and the updater/data boundary, through the target framing functions compiled on the host |
| Synthesis and control | Audio/envelope assertions, 16-voice sustain, voice stealing, mono priority, pedal thresholds and per-part routing, bend modes, aftertouch, Single-mode velocity pan, controller channels, reset and panic |
| Panel and audio quality | Algorithm and operator screens, spectrum span, envelopes, LFO, effects, arp and looper, scope, stereo/mono, sample rate, bit depth and aliasing |
| CPU1 and flash | Serial-versus-worker PCM and full voice-state comparisons across all 32 algorithms, stereo split, early deadline and partial worker failure; separate wait and flash-gating tests |

## Target and emulator

Set `JIELI_TOOLCHAIN` and `AC79_SDK` as in the [build instructions](../README.md).
Add `--target` to compile and package the guarded dual-core and single-core builds.
For emulator coverage, install Rust and Cargo. Use a dedicated emulator checkout because
the suite copies its Rust harness into the emulator's examples directory.

```sh
git clone https://github.com/shcherbakov7/m-wave-fm1-browser-emulator /tmp/fm1-emulator
git -C /tmp/fm1-emulator checkout 056621b
git -C /tmp/fm1-emulator apply "$PWD/tests/emulator/pi32v2.patch"
python3 tests/run_suite.py --emulator /tmp/fm1-emulator
```

The patch adds PI32v2 instruction forms reached by FM Lab. The native emulator runs the
actual `.fwsc` from each build. It checks LCD output, silence at idle, a single key, three
held keys, and return to silence after release. A repeat with the dual-core ELF checks the
guest's active voice count and sends a generated bank through the firmware receive mailbox.
The test checks the guest write status and compares all 4,096 bank bytes directly against emulated NOR. Physical USB
delivery and persistence across a hardware power cycle are covered by the checks below.

To enable the emulator's optional interpreter versus WebAssembly JIT comparison, run this
from the FM Lab repository root after building the firmware:

```sh
FM1_FIRMWARE="$PWD/build/fmlab.fwsc" cargo test --release --locked \
    --manifest-path /tmp/fm1-emulator/emulator/Cargo.toml -p fm1-emu --lib \
    wasmjit::tests::firmware_instructions_match_the_interpreter -- --ignored --exact
```

## Byte-for-byte baseline

The firmware should pass the generated regression suite and the external fixture suite before
we use a commit as a reference. The latter reads fixtures from a Texed checkout and verifies
their SHA-256 hashes before running FM Lab.

```sh
git clone https://github.com/WouterVanNifterick/texed /tmp/texed
git -C /tmp/texed checkout 21a92be
python3 tests/run_suite.py --texed /tmp/texed --emulator /tmp/fm1-emulator
```

The external check compares complete returned frames, including Yamaha header, payload and
checksum. It covers both halves of the archived factory cartridge and internal dumps,
a factory voice bank, a TX802 voice/supplement pair, performance memory, two user tuning
tables and a system record. The host process restart check covers the file-backed voice
banks and cartridge scaling data. Performance memory, system settings and internal tuning
also get immediate readback checks.

For a release baseline, record the full FM Lab and emulator revisions, the JieLi compiler
and SDK versions, the build command, test logs, and the SHA-256 of each tested firmware
image. Rebuild from those pinned inputs and compare the firmware files as well as their
SysEx replies. Keep expected intentional transformations in separate cases, such as
clearing the retired operator-waveform bits.

### Field-edit coverage

`python3 tests/run_suite.py --only dx7ii_roundtrip` sends parameter changes through
FM Lab's normal SysEx handler and compares complete replies, including unrelated bytes
and the recalculated checksum. The packed AMEM cases also save the edited voice and
request the resulting bank.

| Data | Tested edits | Source of expected bytes |
| --- | --- | --- |
| ACED and AMEM | All 49 ACED positions, out-of-range bit fields, and seven packed AMEM fields after saving a voice | [Texed ACED/AMEM codec](https://github.com/WouterVanNifterick/texed/blob/21a92be/texed-ts/packages/dx7-format/src/amem.ts) |
| PCED | Mode, voice references, tuning selection, controller routing, pan and its four rates and levels, and other performance settings | [Texed performance parser](https://github.com/WouterVanNifterick/texed/blob/21a92be/texed-ts/packages/dx7-format/src/performance.ts) for mode and voice reference positions. Remaining live edits assert FM Lab's current byte mapping. |
| Tuning | Every key in the edit table and recall from both user slots without modifying either saved table | [Texed microtuning codec](https://github.com/WouterVanNifterick/texed/blob/21a92be/texed-ts/packages/dx7-format/src/microtuning.ts) for the table format. Selector and slot mapping assert FM Lab's current behaviour. |
| Fractional scaling | Every operator offset and key group, with invalid operator, group and value cases | Archived factory SysEx for the nibble encoding. Live edit selectors assert FM Lab's current byte mapping. |
| System | Channels, device number, assignable controllers, and other selected system settings | Archived system dump for framing and payload size. Live edits assert FM Lab's current byte mapping. |
| RAM4 | Complete tuning and scaling records, checksum rejection, protection and simulated restart | Generated records and external factory scaling frames. No independent one-field hardware capture. |

Yamaha's [TX802 MIDI System Exclusive Messages](https://github.com/asb2m10/dexed/blob/c314161/doc/TX802-SYSEX.pdf)
names `19 4D vv` **Voice Data Receive Block** in section 1.4. Values 0 and 1
choose voices 1–32 and 33–64. Section 2.2 lists that same parameter change
before a voice memory bulk dump, matching the DX7II factory archives. The
DX7II owner's manual, page 81, also describes the two Receive Block values.

Yamaha's DX7s Owner’s Manual independently documents the identical group and parameter
number (MIDI Data Format, Add-14, parameter 77). Page 77 says both transmit and receive
block are saved in System Setup, and page 65 says System Setup is retained in internal
memory. The parameter-change receive description says the corresponding setting is
changed, with a caveat while that parameter is displayed on the LCD. The TX802
specification also lists Receive Block in its System Setup data (Table 6).
These references support a retained setting rather than a two-second, one-transfer latch
on the Yamaha family. They establish the saved behaviour for the DX7s. The DX7II FD/D
manual identifies the same setting on page 81 without specifying its lifetime.

FM Lab keeps the receive half across idle time and multiple incoming banks. When a
Yamaha System Setup is loaded, the command updates its receive byte and uses the existing
settings save path. The transmit half remains independent. Without a Yamaha System Setup,
the selection is kept in RAM per device number, and also selects a bank for FM Lab librarian
readback. The tests verify these routes, delayed transfers, repeated transfers, invalid
values, and device isolation.

To verify power-cycle behaviour on a DX7II FD/D, set the upper block once, send two
distinguishable unmarked banks after a delay, then power-cycle and repeat without
reselecting. Back up both halves before running this check.

Documented Yamaha before-and-after captures remain the independent reference for the live-edit
mappings recorded here as FM Lab's contract. The checks below cover physical transport and storage.

## Physical FM-1 checks

Use a backed-up device and an unused bank or cartridge area. The emulator checks above use
the modeled panel and audio path. Hardware verification covers these remaining paths.

1. Cold boot each CPU configuration, play single notes and chords, and check the audio and
   display during fast edits. Read CPU1 status and underrun counters under a dense patch.
2. Connect as USB MIDI. Use a librarian to send and request known-good VCED/ACED and VMEM/AMEM
   pairs. Compare replies byte-for-byte after accounting for the configured device number.
   Repeat with two consecutive transfers and a damaged checksum, then power-cycle and
   request the saved bank.
3. Store two distinct tuning tables, recall each via a performance and measure the pitches.
   Verify fractional scaling with a patch whose operator level changes audibly across keys.
4. Use a dual performance with distinct receive channels. Verify voice selection, note release,
   sustain and sostenuto routing, bend, pressure, and stereo outputs.
5. Verify cartridge operations with a known RAM4 image, including protected writes and
   persistence across a power cycle.
