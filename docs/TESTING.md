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
| Synthesis and control | Audio/envelope assertions, 16-voice sustain, voice stealing, mono priority, pedal thresholds and per-part routing, bend modes, aftertouch, controller channels, reset and panic |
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
guest's active voice count as well.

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
