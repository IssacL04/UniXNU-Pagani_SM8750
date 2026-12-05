#!/usr/bin/env python3
"""Run the selected arm64e XNU cache rebaser on signed 22H384 SystemOS pages."""
import argparse
import json
import mmap
import os
from pathlib import Path
import re
import runpy
import secrets
import struct
import subprocess
import sys
import tempfile

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn import arm64_const as arm


def link_rebaser(tree, work):
    sys.path.insert(0, str(tree / 'scripts'))
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from kc_image import Image
    compile_command = runpy.run_path(str(tree / 'scripts/build-arm-platform.py'))['compile_command']
    objects = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT'
    record = json.loads((objects / 'vm_shared_region.o.json').read_text().strip().rstrip(','))
    source = (tree / '.cache/xnu-work/osfmk/vm/vm_shared_region.c').read_text()
    check = re.search(r'^static kern_return_t\nvm_shared_region_slide_sanity_check_v5\(.*?^\}', source, re.S | re.M)
    (work / 'slide-sanity.inc').write_text(check[0])
    fixture = Path(__file__).resolve().parent / 'fixtures/ios18-shared-region.c'
    subprocess.run([*compile_command(record, fixture, work / 'check.o'), '-I', work,
                    '-Wno-unsafe-buffer-usage', '-Wno-missing-include-dirs', '-Wno-documentation'],
                   cwd=record['directory'], check=True)
    binary = work / 'rebase'
    linker = Path(os.environ.get('UNIXNU_TOOLCHAIN', '/opt/unixnu-linux')) / 'CommandLineTools/usr/bin/ld'
    subprocess.run([linker, '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0',
                    '-static', '-dead_strip', '-e', '_check_page', '-u', '_check_geometry',
                    '-pagezero_size', '0x4000', '-o', binary, work / 'check.o',
                    objects / 'vm_shared_region.o', objects / 'pcb.o'], check=True)
    return Image(binary.read_bytes())


def run(tree, systemos):
    report = json.loads((tree / 'build/ios18-root-userspace.json').read_text())
    files = report['volumes']['systemos']['files']
    audit = runpy.run_path(str(Path(__file__).with_name('check-ios18-root-userspace.py')))
    info, dest, original, counts, stop = 0x200000, 0x210000, 0x220000, 0x228000, 0x230000
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        image = link_rebaser(tree, work)
        cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        cpu.ctl_set_cpu_model(arm.UC_CPU_ARM64_MAX)
        symbols = {name: pc for pc, names in image.symbols().items() for name in names}
        for s in image.segments:
            if s['size'] and s['name'] != '__PAGEZERO':
                cpu.mem_map(s['va'], (s['size'] + 4095) & -4096)
                cpu.mem_write(s['va'], image.data[s['fileoff']:s['fileoff'] + s['filesize']])
        cpu.mem_map(info, 0x50000)
        cpu.reg_write(arm.UC_ARM64_REG_SP, 0x24f000)
        cpu.cpr_write(3, 6, 1, 1, 0, (3 << 16) | (1 << 10) | 1)
        cpu.cpr_write(3, 4, 1, 1, 0, (3 << 40) | (1 << 31))
        cpu.cpr_write(3, 0, 2, 0, 2, 25 | (25 << 16) | (2 << 30))
        for crm in (1, 2):
            for op2 in range(4):
                cpu.cpr_write(3, 0, 2, crm, op2, secrets.randbits(64))
        cpu.cpr_write(3, 0, 1, 0, 0, (1 << 31) | (1 << 30) | (1 << 27) | (1 << 13))

        def call(name, *args):
            for i, value in enumerate(args):
                cpu.reg_write(getattr(arm, 'UC_ARM64_REG_X' + str(i)), value)
            cpu.reg_write(arm.UC_ARM64_REG_LR, stop)
            cpu.emu_start(symbols[name], stop, count=500000)
            assert cpu.reg_read(arm.UC_ARM64_REG_PC) == stop, name
            return cpu.reg_read(arm.UC_ARM64_REG_W0)

        maps = tested = pointers = 0
        for path, signed in files.items():
            if not any('slide' in m for m in signed['mappings']):
                continue
            member = audit['extract'](systemos, path, work)
            with member.open('rb') as fp, mmap.mmap(fp.fileno(), 0, access=mmap.ACCESS_READ) as data:
                sig, size = struct.unpack_from('<QQ', data, 40)
                audit['check_signature'](data, sig, size, {(bytes.fromhex(signed['cdhash']), 2)}, 14)
                table, count = struct.unpack_from('<II', data, 312)
                for addr, _, fileoff, at, length, _, _, _ in struct.iter_unpack('<6Q2I', data[table:table + 56 * count]):
                    if not length:
                        continue
                    assert length <= dest - info
                    cpu.mem_write(info, data[at:at + length])
                    assert call('_check_geometry', info, length, 14) == 0
                    assert call('_check_geometry', info, length, 12) == 5  # KERN_FAILURE before pager creation
                    maps += 1
                    version, page, pages = struct.unpack_from('<III', data, at)
                    assert version == 5 and page == 16384
                    starts = struct.unpack_from(f'<{pages}H', data, at + 24)
                    active = [i for i, offset in enumerate(starts) if offset != 0xffff]
                    sample = {active[0], active[len(active) // 2], active[-1]} if active else set()
                    if 0xffff in starts:
                        sample.add(starts.index(0xffff))
                    for index in sorted(sample):
                        offset = fileoff + index * page
                        raw = data[offset:offset + page]
                        cpu.mem_write(original, raw)
                        for slide in (0, 0x4000000):
                            cpu.mem_write(dest, raw)
                            n = call('_check_page', info, dest, original, addr + index * page + slide, index, slide, counts)
                            assert n <= page // 8, (path, index, slide, n)
                            pointers += n
                            tested += 1
        ia, da = struct.unpack('<II', cpu.mem_read(counts, 8))
        assert maps and tested and pointers and ia and da, (ia, da)
        print(f'PASS: {maps} signed v5 tables accepted at 16 KiB and rejected at 4 KiB before pager setup')
        print(f'PASS: {tested} page/slide combinations, {pointers} fixups checked with the compiled arm64e rebaser; '
              'IA/DA use emulator test keys')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--systemos', type=Path, required=True)
    args = parser.parse_args()
    run(args.tree.resolve(), args.systemos.resolve())
