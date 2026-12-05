#!/usr/bin/env python3
"""Exercise the Pagani GOP handoff, Darwin 24 console mode selection and 32-bit glyph renderer on the host."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib


def function(text, name):
    """Extract a top-level XNU C definition, retaining its arguments and body."""
    return re.search(r'^' + name + r'\([^;{}]*\)\s*\{.*?^\}', text, re.M | re.S)[0]


def run(tree, uefi):
    xnu = tree / '.cache/xnu-work'
    video = (xnu / 'osfmk/console/video_console.c').read_text()
    pe = (xnu / 'pexpert/arm/pe_init.c').read_text()
    args = (xnu / 'pexpert/gen/bootargs.c').read_text()
    # Include the real boot-arg scanner and its numeric/string helpers; omit the unrelated device-tree routines.
    scanner = args[args.index('typedef boolean_t (*argsep_func_t)'):args.index('boolean_t\nPE_imgsrc_mount_supported')]
    board = tomllib.loads((Path(__file__).resolve().parents[1] / 'board.toml').read_text())
    cmdline = board['os_overrides']['ios-18.7.11-22H384']['payload']['kernel_args']
    platform = (uefi / 'Platforms/OnePlus/paganiPkg/pagani.dsc').read_text()
    width, height, depth = (int(re.search(r'PcdFrameBuffer' + field + r'\|(\d+)', platform)[1])
                            for field in ('Width', 'Height', 'ColorDepth'))
    assert (width, height, depth) == (1216, 2640, 32)
    header = (xnu / 'pexpert/pexpert/pexpert.h').read_text()
    modes = re.findall(r'^#define kPE(?:Text|Graphics)Mode[ \t]+\d+', header, re.M)
    source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#undef NULL
#include "BootVideo.h"
VOID *EFIAPI ZeroMem(VOID *p, UINTN n) { return memset(p, 0, n); }
#undef __x86_64__
typedef int boolean_t;
static char *command_line;
static char *PE_boot_args(void) { return command_line; }
''' + scanner + '\n' + '\n'.join(modes) + r'''
struct { struct { UINT64 v_display; } video; } PE_state;
static int selected;
static void check_for_panic_log(void) {}
static void PE_initialize_console(void *info, int mode) { assert(info == &PE_state.video); selected = mode; }
void
''' + function(pe, 'PE_create_console') + r'''
#include "iso_font.c"
static struct { uintptr_t v_baseaddr; unsigned v_rowbytes; } vinfo;
static unsigned char *vc_rendered_font;
static int vc_rendered_char_size;
static uint32_t storage[ISO_CHAR_WIDTH * ISO_CHAR_HEIGHT];
#define vc_rendered_char ((unsigned char *)storage)
static uint32_t vc_color_back = 0, vc_color_fore = 0xffffff;
''' + '\n'.join(re.findall(r'^#define ATTR_\w+[ \t]+\d+', video, re.M)) + '\nstatic void\n' + function(
        video, 'vc_render_char') + '\nstatic void\n' + function(video, 'vc_paint_char_32') + r'''
static void mode(char *line, UINT64 display, int expected) {
    command_line = line; PE_state.video.v_display = display; selected = -1;
    PE_create_console(); assert(selected == expected);
}
int main(int argc, char **argv) {
    assert(argc == 2);
    for (unsigned stride = WIDTH; stride <= WIDTH + 16; stride += 16) {
        size_t pixels = (size_t)stride * HEIGHT;
        const uint32_t untouched = 0x59595959;
        uint32_t *allocation = malloc((pixels + 2) * sizeof(*allocation)); assert(allocation);
        memset(allocation, 0x59, (pixels + 2) * sizeof(*allocation));
        uint32_t *fb = allocation + 1;
        EFI_GRAPHICS_OUTPUT_MODE_INFORMATION info = { .HorizontalResolution = WIDTH, .VerticalResolution = HEIGHT,
            .PixelsPerScanLine = stride, .PixelFormat = PixelBlueGreenRedReserved8BitPerColor };
        EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE descriptor = { .Info = &info, .SizeOfInfo = sizeof(info),
            .FrameBufferBase = (uintptr_t)fb, .FrameBufferSize = pixels * 4 };
        EFI_GRAPHICS_OUTPUT_PROTOCOL gop = { .Mode = &descriptor };
        UINT64 handoff[6];
        assert(DarwinBootVideoFromGop(&gop, handoff) == EFI_SUCCESS && handoff[1] == 1);
        assert(handoff[2] == 4 * stride && handoff[3] == WIDTH && handoff[4] == HEIGHT && handoff[5] == 32);
        mode(argv[1], handoff[1], kPETextMode); mode("serial=0", handoff[1], kPEGraphicsMode);
        mode("-verbose", handoff[1], kPEGraphicsMode); mode("", 0, kPETextMode);
        vinfo.v_baseaddr = handoff[0]; vinfo.v_rowbytes = handoff[2];
        unsigned col = WIDTH / ISO_CHAR_WIDTH - 1, row = HEIGHT / ISO_CHAR_HEIGHT - 1;
        vc_paint_char_32(col, row, 'X', 0, 0, 0);
        unsigned lit = 0;
        for (unsigned y = 0; y < HEIGHT; y++) for (unsigned x = 0; x < stride; x++) {
            uint32_t expected = untouched;
            if (x / ISO_CHAR_WIDTH == col && y / ISO_CHAR_HEIGHT == row) {
                unsigned bits = iso_font['X' * ISO_CHAR_HEIGHT + y % ISO_CHAR_HEIGHT];
                expected = (bits & (1u << (x % ISO_CHAR_WIDTH))) ? vc_color_fore : vc_color_back;
                lit += expected == vc_color_fore;
            }
            assert(fb[(size_t)y * stride + x] == expected);
        }
        assert(lit && lit < ISO_CHAR_WIDTH * ISO_CHAR_HEIGHT);
        assert(allocation[0] == untouched && allocation[pixels + 1] == untouched);
        free(allocation);
    }
}
'''
    headers = uefi / 'Mu_Basecore/MdePkg/Include'
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'console'
        subprocess.run(['clang', '-std=gnu11', '-O2', '-fshort-wchar', '-I', headers, '-I', headers / 'X64',
                        '-I', tree / 'drivers/PaganiDarwinBoot/DarwinBootPkg/Driver', '-I', xnu / 'osfmk/console',
                        f'-DWIDTH={width}', f'-DHEIGHT={height}', '-x', 'c', '-', '-o', binary], input=source,
                       text=True, check=True)
        subprocess.run([binary, ' '.join(cmdline)], check=True)
    print('PASS: four console modes; GOP handoff and bottom-right XNU glyph at 1216x2640 with tight and padded rows')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', required=True, type=Path)
    parser.add_argument('--uefi', required=True, type=Path)
    options = parser.parse_args()
    run(options.tree.resolve(), options.uefi.resolve())
