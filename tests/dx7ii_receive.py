"""Run the USB receiver's framing functions on the host, without USB timing."""
# SPDX-License-Identifier: GPL-3.0-only

from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / "firmware/src/usb.c").read_text()


def section(start, end):
    offset = source.index(start)
    return source[offset:source.index(end, offset)]


harness = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define FELUCCA_OTA 1
#define RING_PUBLISH() __asm__ volatile("" ::: "memory")

static struct {
    unsigned sx_on, sx_len, uboot_req, ota_req;
    uint8_t sysex[6];
} usb;
"""
harness += section("static uint8_t sx_frame[", "#define SXQ")
harness += section("static int sysex_is_dx7ii_supplement(", "/* one USB-MIDI event packet").replace(
    "\n#endif\n\nstatic void sysex_byte", "\n\nstatic void sysex_byte", 1
)
harness += section("static int ota_frame_get(", "\n#endif")
harness += r"""
static void send(const uint8_t *frame, unsigned length)
{
    sysex_byte(0xF0);
    for (unsigned i = 0; i < length; i++)
        sysex_byte(frame[i]);
    sysex_byte(0xF7);
}

static void expect(const uint8_t *frame, unsigned length)
{
    const uint8_t *p;
    uint32_t n;
    assert(ota_frame_get(&p, &n));
    assert(n == length && !memcmp(p, frame, n));
    ota_frame_done();
}

static void expect_empty(void)
{
    const uint8_t *p;
    uint32_t n;
    assert(!ota_frame_get(&p, &n));
}

int main(void)
{
    const uint8_t aced[65] = {0x43, 0x03, 0x7E, 0, 59,
        'L', 'M', ' ', ' ', '8', '9', '7', '3', 'A', 'E'};
    const uint8_t amem[1126] = {0x43, 0x03, 6, 8, 0x60};
    const uint8_t universal_amem[1136] = {0x43, 0x03, 0x7E, 8, 0x6A,
        'L', 'M', ' ', ' ', '8', '9', '7', '3', 'A', 'M'};
    const uint8_t vced[161] = {0x43, 0x03, 0, 1, 0x1B};
    const uint8_t vmem[4102] = {0x43, 0x03, 9, 0x20, 0};
    const uint8_t updater[] = {0x22, 0x24, 0x35, 0x7D, 0};

    send(aced, sizeof aced);
    send(vced, sizeof vced);
    expect(aced, sizeof aced);
    expect(vced, sizeof vced);
    expect_empty();

    send(amem, sizeof amem);
    send(vmem, sizeof vmem);
    expect(amem, sizeof amem);
    expect(vmem, sizeof vmem);
    expect_empty();

    send(universal_amem, sizeof universal_amem);
    send(vmem, sizeof vmem);
    expect(universal_amem, sizeof universal_amem);
    expect(vmem, sizeof vmem);
    expect_empty();

    send(vmem, sizeof vmem);
    send(aced, sizeof aced);
    expect(vmem, sizeof vmem);
    expect_empty();

    send(updater, sizeof updater);
    expect(updater, sizeof updater);
    expect_empty();

    puts("DX7II USB receive framing passed");
}
"""

with tempfile.TemporaryDirectory() as directory:
    c_file = Path(directory) / "dx7ii_receive.c"
    executable = c_file.with_suffix("")
    c_file.write_text(harness)
    subprocess.run(
        ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", str(c_file), "-o", str(executable)],
        check=True,
    )
    subprocess.run([str(executable)], check=True)
