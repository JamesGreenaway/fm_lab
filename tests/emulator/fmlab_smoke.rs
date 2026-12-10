// SPDX-License-Identifier: GPL-3.0-only
use fm1_emu::{cpu::Cpu, firmware::Firmware, gpio::panel_contact};
use std::{env, path::Path};

fn window(cpu: &mut Cpu, label: &str, instructions: u64) -> f64 {
    cpu.bus.audio.samples.clear();
    cpu.step_many(instructions).unwrap_or_else(|err| {
        panic!("{label}: pc={:#x} after {} instructions: {err}", cpu.pc, cpu.steps)
    });
    let audio = &cpu.bus.audio.samples;
    assert!(!audio.is_empty(), "{label}: no guest audio DMA frames");
    let rms = (audio.iter().map(|s| (s[0] as f64).powi(2) + (s[1] as f64).powi(2)).sum::<f64>() / (2 * audio.len()) as f64).sqrt();
    println!("{label}: pc={:#x}, ticks={}, frames={}, LCD={}, visible={}, RMS={rms:.2}", cpu.pc, cpu.bus.oscillator_ticks, audio.len(), cpu.bus.lcd.pixels_written, cpu.bus.screen_visible());
    rms
}

fn key(cpu: &mut Cpu, id: usize, down: bool) {
    let (column, row) = panel_contact(id).unwrap();
    cpu.bus.devices.gpio.press(column, row, down).unwrap();
}

fn main() {
    let path = env::args().nth(1).unwrap();
    let firmware = Firmware::load(Path::new(&path)).unwrap();
    let mut cpu = Cpu::new(firmware.bus().unwrap(), firmware.entry);
    cpu.r[0] = 0x01c7_fe08;
    window(&mut cpu, "boot", 100_000_000);
    let idle = window(&mut cpu, "idle", 20_000_000);
    key(&mut cpu, 14, true);
    let note = window(&mut cpu, "one note", 12_000_000);
    key(&mut cpu, 18, true);
    key(&mut cpu, 21, true);
    let chord = window(&mut cpu, "three held notes", 12_000_000);
    if Path::new(&path).extension().is_some_and(|extension| extension == "elf") {
        let address = firmware.symbols.get("v_lit").expect("ELF must include v_lit");
        let voices = cpu.bus.read(*address, 4).unwrap().count_ones();
        println!("held voice count: {voices}");
        assert_eq!(voices, 3);
    }
    for id in [14, 18, 21] {
        key(&mut cpu, id, false);
    }
    let release = window(&mut cpu, "release", 40_000_000);
    assert!(cpu.bus.screen_visible(), "LCD never became visible");
    assert_eq!(idle, 0.0, "keys-up audio must start at silence");
    assert!(note > idle * 4.0 && note > 0.0, "first key must produce audio");
    assert!(chord > idle * 4.0 && chord > 0.0, "held chord must produce audio");
    assert!(release < chord, "note release must decay");
    for _ in 0..7 {
        window(&mut cpu, "release tail", 120_000_000);
    }
    let settled = window(&mut cpu, "settled", 40_000_000);
    assert!(settled <= idle + 1.0, "audio must return to idle");
}
