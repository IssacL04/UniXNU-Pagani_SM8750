#!/usr/bin/env python3
"""Run the selected arm64e XNU cache rebaser on signed 22H384 SystemOS pages."""
import argparse
from functools import partial
import json
import mmap
from pathlib import Path
import re
import runpy
import struct
import subprocess
import sys
import tempfile


def compile_fixture(tree, work):
    sys.path.insert(0, str(tree / 'scripts'))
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
    return [work / 'check.o', objects / 'vm_shared_region.o', objects / 'pcb.o']


def check_pages(tree, cpu, call, enter_consumer, return_to_pager, target_region, *, systemos):
    report = json.loads((tree / 'build/ios18-root-userspace.json').read_text())
    files = report['volumes']['systemos']['files']
    audit = runpy.run_path(str(Path(__file__).with_name('check-ios18-root-userspace.py')))
    info, dest, original, counts = (0x5000000 + n for n in (0, 0x10000, 0x20000, 0x28000))
    cpu.mem_map(info, 0x30000)
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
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
                            va = addr + index * page + slide
                            assert call('_slide_page', info, dest, va, index, slide, target_region) == 0
                            entry_state = enter_consumer()
                            n = call('_check_page', info, dest, original, va, index, slide, counts)
                            return_to_pager(entry_state)
                            assert n <= page // 8, (path, index, slide, n)
                            pointers += n
                            tested += 1
        ia, da = struct.unpack('<II', cpu.mem_read(counts, 8))
        assert maps and tested and pointers and ia and da, (ia, da)
        print(f'PASS: {maps} signed v5 tables accepted at 16 KiB and rejected at 4 KiB before pager setup')
        print(f'PASS: {tested} page/slide combinations, {pointers} fixups checked with the compiled arm64e rebaser; '
              f'{ia} IA and {da} DA signatures verified at EL0 after cross-task paging')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--systemos', type=Path, required=True)
    args = parser.parse_args()
    harness = runpy.run_path(str(Path(__file__).with_name('test-ios18-private-pac.py')))
    harness['run'](args.tree.resolve(), page_fixture=compile_fixture,
                   page_check=partial(check_pages, systemos=args.systemos.resolve()))
