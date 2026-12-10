// SPDX-License-Identifier: GPL-3.0-only
use fm1_emu::{cpu::Cpu, firmware::Firmware, gpio::panel_contact};
use std::{env, fs, path::Path};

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

fn write_bank(cpu: &mut Cpu, firmware: &Firmware, path: &str) {
    let bank = fs::read(path).expect("read bank test fixture");
    assert_eq!(bank.len(), 4104);
    assert_eq!((bank[0], bank[bank.len() - 1]), (0xf0, 0xf7));
    let body = &bank[1..bank.len() - 1];
    let symbols = &firmware.symbols;
    let data = symbols["sx_frame"];
    let ready = symbols["sx_ready"];
    assert_eq!(cpu.bus.read(ready, 1).unwrap(), 0);
    // Publish a complete message at the receive mailbox so the actual guest
    // service performs validation, erase and program against emulated NOR.
    for (i, byte) in body.iter().enumerate() {
        cpu.bus.write(data + i as u32, *byte as u32, 1).unwrap();
    }
    cpu.bus.write(symbols["sx_frame_len"], body.len() as u32, 4).unwrap();
    cpu.bus.write(ready, 1, 1).unwrap();
    for _ in 0..500 {
        if cpu.bus.read(ready, 1).unwrap() == 0 {
            break;
        }
        cpu.step_many(1_000_000).expect("execute flash write");
    }
    assert_eq!(cpu.bus.read(ready, 1).unwrap(), 0, "bank write timed out");
    let message = cpu.bus.read(symbols["flash_msg"], 4).unwrap();
    let status: Vec<_> = (0..48)
        .map(|i| cpu.bus.read(message + i, 1).unwrap() as u8)
        .take_while(|&byte| byte != 0)
        .collect();
    let status = String::from_utf8(status).unwrap();
    println!("bank write status: {status}");
    assert_eq!(status, "BANK 1 RECEIVED");

    // Read bank 1 directly from the NOR model via its SPI registers. This
    // distinguishes a successful status message from a correctly written bank.
    const FLASH_CS: u32 = 0x500c0;
    const SPI_DATA: u32 = 0x11c08;
    const BANK_ADDRESS: u32 = 0x0fd000;
    let port = cpu.bus.read(FLASH_CS, 4).unwrap();
    cpu.bus.write(FLASH_CS, port & !1, 4).unwrap();
    for byte in [0x03, BANK_ADDRESS >> 16, (BANK_ADDRESS >> 8) & 255, BANK_ADDRESS & 255] {
        cpu.bus.write(SPI_DATA, byte, 4).unwrap();
    }
    let stored: Vec<_> = (0..16 + 4096).map(|_| {
        cpu.bus.write(SPI_DATA, 0xff, 4).unwrap();
        cpu.bus.read(SPI_DATA, 4).unwrap() as u8
    }).collect();
    cpu.bus.write(FLASH_CS, port | 1, 4).unwrap();
    assert_eq!(&stored[..8], b"FMLB\x00\x10\x00\x00");
    assert_eq!(&stored[16..], &bank[6..4102], "packed voice data in NOR");
    println!("bank 1 NOR readback: 4096 voice bytes match");
}

fn main() {
    let mut args = env::args().skip(1);
    let path = args.next().expect("firmware path");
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
    if let Some(bank) = args.next() {
        write_bank(&mut cpu, &firmware, &bank);
    }
}
