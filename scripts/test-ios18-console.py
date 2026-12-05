#!/usr/bin/env python3
"""Exercise the GOP handoff and Darwin 24 text console before and after IOKit attaches."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import tomllib


def function(text, name):
    """Extract one XNU function starting at the function name."""
    return re.search(r'^' + name + r'\([^;{}]*\)\s*\{.*?^\}', text, re.M | re.S)[0]


def between(source, start, end):
    return source[source.index(start):source.index(end, source.index(start))]


def run(tree, uefi):
    xnu = tree / '.cache/xnu-work'
    console = xnu / 'osfmk/console'
    video = (console / 'video_console.c').read_text()
    vc = (console / 'video_console.h').read_text()
    pe = (xnu / 'pexpert/arm/pe_init.c').read_text()
    pe_gen = (xnu / 'pexpert/gen/pe_gen.c').read_text()
    startup = (xnu / 'osfmk/kern/startup.c').read_text()
    startup_header = (xnu / 'osfmk/kern/startup.h').read_text()
    header = (xnu / 'pexpert/pexpert/pexpert.h').read_text()
    args = (xnu / 'pexpert/gen/bootargs.c').read_text()
    scripts = Path(__file__).resolve().parent
    board = tomllib.loads((scripts.parent / 'board.toml').read_text())
    payload = board['os_overrides']['ios-18.7.11-22H384']['payload']
    cmdline = payload['kernel_args']
    window = int((board['payload']['adt'] | payload['adt'])['owned_memory_size'], 0)
    pkg = uefi / Path(board['firmware']['dsc']).parent
    platform = (uefi / board['firmware']['dsc']).read_text()
    width, height, depth = (int(re.search(r'PcdFrameBuffer' + field + r'\|(\d+)', platform)[1])
                            for field in ('Width', 'Height', 'ColorDepth'))
    assert (width, height, depth) == (1216, 2640, 32)
    memory = (pkg / 'Library/MemoryMapLib/MemoryMapLib.c').read_text()
    region = re.search(r'\{"Display_Reserved",\s*(0x\w+),\s*(0x\w+),\s*AddMem, MEM_RES, SYS_MEM_CAP, Reserv, WRITE_THROUGH_XN\}', memory)
    base, size = (int(value, 16) for value in region.groups())
    captured = scripts.parent / 'sysinfo/live.dtb'
    if captured.is_file():
        reg = subprocess.check_output(['fdtget', '-t', 'x', captured, '/reserved-memory/splash_region', 'reg'], text=True)
        assert [int(value, 16) for value in reg.split()] == [base >> 32, base & 0xffffffff, size >> 32, size & 0xffffffff]
        print(f'PASS: firmware display range matches the captured FDT ({base:#x}, {size:#x} bytes)')
    assert (width + 16) * height * (depth // 8) <= size
    gop = (uefi / 'Silicon/Silicium/SiliciumPkg/Drivers/SimpleFbDxe/SimpleFb.c').read_text()

    # Compile the ARM console control path and the complete VT100 and glyph
    # implementation. Supply the host framebuffer, VM and lock primitives in C.
    types = [between(header, 'enum {\n\tkPEScaleFactorUnknown', 'typedef struct PE_Video'),
             'typedef struct PE_Video PE_Video;',
             between(header, '#define kPEGraphicsMode', 'extern void PE_display_icon'),
             between(vc, 'enum{\n\tkVCDarkReboot', '#if XNU_KERNEL_PRIVATE'),
             between(vc, 'struct vc_info {', 'struct vc_progress_element {'),
             'typedef enum {' + between(startup_header, 'STARTUP_SUB_NONE =', '});') + '} startup_subsystem_id_t;']
    front = between(video, 'struct vc_info vinfo;', '/*\n * Video Console (Back-End): Icon Control')
    control = between(video, 'static boolean_t gc_acquired ', '#if defined(XNU_TARGET_OS_OSX)\n\n// redraw')
    scanner = between(args, 'typedef boolean_t (*argsep_func_t)', 'boolean_t\nPE_imgsrc_mount_supported')
    pmap = (xnu / 'osfmk/arm/pmap/pmap.c').read_text()
    iomap = (xnu / 'osfmk/arm/io_map.c').read_text()
    routines = (xnu / 'osfmk/arm64/machine_routines.c').read_text()
    # The selected Mach-O must pass VM_WIMG_WCOMB to the production mapper.
    obj = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/video_console.o'
    code = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--no-show-raw-insn', obj], text=True)
    call = r'bl\s+_ml_io_map_unmappable\b'
    call_flags = re.findall(r'mov\s+w2, #(0x[0-9a-f]+|\d+)\s*\n\s*[0-9a-f]+:\s+' + call, code)
    assert len(re.findall(call, code)) == len(call_flags) and {int(f, 0) for f in call_flags} == {6}, call_flags
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / 'gop.inc').write_text('EFI_STATUS\n' + between(gop, 'SetFrameBufferModeDetails (',
                                                              '\nEFI_STATUS\nCreateFrameBufferConfig'))
        (work / 'xnu-types.inc').write_text('\n'.join(types))
        (work / 'xnu-iomap.inc').write_text('\n'.join(
            'static uintptr_t\n' + function(source, name) for source, name in
            ((pmap, 'pmap_map_bd_with_options'), (pmap, 'pmap_map_bd'), (iomap, 'io_map'),
             (routines, 'ml_io_map_unmappable'), (routines, 'ml_io_map'))))
        # Preprocess the selected pmap compile record, including CPU-specific MAIR definitions.
        record = json.loads((obj.parent / 'pmap.o.json').read_text().strip().rstrip(','))
        sys.path.insert(0, str(tree / 'scripts'))
        compile_command = runpy.run_path(str(tree / 'scripts/build-arm-platform.py'))['compile_command']
        macros = work / 'pmap-macros'
        subprocess.run([*compile_command(record, record['file'], macros), '-E', '-dM', '-Wno-missing-include-dirs'],
                       cwd=record['directory'], check=True)
        names = ('ARM_PTE_(?:TYPE_VALID|AF|NX|PNX|AP|SH|ATTRINDX)|AP_(?:RWNA|RONA)|SH_OUTER_MEMORY|'
                 'CACHE_ATTRINDX_(?:WRITECOMB|DISABLE|POSTED|POSTED_REORDERED|POSTED_COMBINED_REORDERED)|'
                 r'PMAP_MAP_BD_\w+|VM_WIMG_(?:IO|WCOMB)|VM_MEM_(?:COHERENT|NOT_CACHEABLE|GUARDED)|'
                 'MAIR_(?:DISABLE|WRITECOMB)|ARM64_BOARD_CONFIG_BCM2837')
        definitions = macros.read_text()
        constants = re.findall(r'^#define (?:' + names + r')\b.*', definitions, re.M)
        (work / 'pte-flags.inc').write_text('\n'.join(constants) + '\n')
        geometry = ('PAGE_(?:SHIFT|SIZE|MASK|MAX_SHIFT|RATIO)|ARM_PG(?:SHIFT|BYTES)|TEST_PAGE_(?:SIZE_4K|RATIO_4)|'
                    'ARM_PTE_(?:EMPTY|COMPRESSED_MASK)')
        (work / 'vm-geometry.inc').write_text('\n'.join(re.findall(
            r'^#define (?:' + geometry + r')\b.*', definitions, re.M)) + '\n')
        arm_init = (xnu / 'osfmk/arm/arm_init.c').read_text()
        (work / 'arm-init-page.inc').write_text(between(arm_init, 'if (args->memSize >', '/* 32-bit apps'))
        (work / 'pte-write.inc').write_text('\n'.join('static void\n' + function(pmap, name)
                                                     for name in ('write_pte_fast', 'write_pte_strong')))
        (work / 'xnu-console.inc').write_text(front + control)
        (work / 'xnu-boot.inc').write_text(scanner + '\nvoid\n' + function(pe, 'PE_create_console') +
                                           '\nvoid\n' + function(pe_gen, 'PE_init_printf'))
        (work / 'xnu-startup.inc').write_text('static const char *\n' + function(startup, 'kernel_startup_name') +
                                              '\nstatic void\n' + function(startup, 'kernel_startup_log') +
                                              '\nvoid\n' + function(startup, 'kernel_startup_initialize_upto'))
        headers = uefi / 'Mu_Basecore/MdePkg/Include'
        binary = work / 'console'
        subprocess.run(['clang', '-std=gnu11', '-O2', '-fshort-wchar', '-I', headers, '-I', headers / 'X64',
                        '-I', tree / 'drivers/PaganiDarwinBoot/DarwinBootPkg/Driver', '-I', console, '-I', work,
                        f'-DWIDTH={width}', f'-DHEIGHT={height}', f'-DFB_BASE={base:#x}ull', scripts / 'fixtures/ios18-console.c',
                        '-o', binary], check=True)
        for stride in (width, width + 16):
            cases = [(' '.join(cmdline), 1, 0, 1), ('serial=0', 1, 0, 0), ('-verbose', 1, 0, 0),
                     ('-v', 0, 0, 0), ('-v', 1, 1, 0)]
            for line, display, serial, early in cases:
                for memory, page in ((window, 16384), (1 << 30, 4096)):
                    for offset in (sorted({0, 4, 4092, page - 4}) if early else (0,)):
                        subprocess.run([binary, line, *map(str, (display, serial, stride, early, offset,
                                                                  memory, page))], check=True)
    print(f'PASS: {window >> 20} MiB board window selects 16 KiB VM pages over four 4 KiB PTEs; '
          'the 1 GiB control selects one 4 KiB PTE per VM page')
    print('PASS: Darwin 24 maps every GOP page as privileged, non-executable, outer-shareable Normal NC; '
          'the next MMIO mapping is disjoint and uses Device memory, including for unaligned GOP bases')
    print('PASS: post-VM physical framebuffer replacement and driver-supplied VA handoff release the exact allocation')
    print('PASS: seven pre-IOKit XNU startup checkpoints on GOP, IOKit reacquisition and message replay, '
          'graphics, headless and serial boots at 1216x2640 with tight and padded rows')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', required=True, type=Path)
    parser.add_argument('--uefi', required=True, type=Path)
    options = parser.parse_args()
    run(options.tree, options.uefi)
