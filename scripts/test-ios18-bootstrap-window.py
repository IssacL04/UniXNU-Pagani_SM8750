#!/usr/bin/env python3
"""Execute Darwin 24's compiled 4 KiB bootstrap mapping on a host with Unicorn 2."""
import argparse
import json
from pathlib import Path
import re
import runpy
import struct
import subprocess
import sys
import tempfile

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE
from unicorn.arm64_const import (UC_ARM64_REG_PC, UC_ARM64_REG_X0, UC_ARM64_REG_X22,
                                 UC_ARM64_REG_X23, UC_ARM64_REG_X24, UC_ARM64_REG_X25)

PAGE, BLOCK, GIB = 4096, 2 << 20, 1 << 30
CODE, POOL = 0x400000, 0x1000000


def bootstrap_code(tree, work):
    gen = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT'
    record = json.loads((gen / 'start.o.json').read_text().strip().rstrip(','))
    sys.path.insert(0, str(tree / 'scripts'))
    compile_command = runpy.run_path(str(tree / 'scripts/build-arm-platform.py'))['compile_command']
    labelled = work / 'start-labels.o'
    subprocess.run([*compile_command(record, record['file'], labelled), '-Wa,-L'], cwd=record['directory'], check=True)
    for obj in (gen / 'start.o', labelled):
        binary = work / (obj.stem + '.bin')
        subprocess.run(['llvm-objcopy', '--dump-section', f'__TEXT,__text={binary}', obj, work / 'copy.o'], check=True)
    code = (work / 'start.bin').read_bytes()
    if code != (work / 'start-labels.bin').read_bytes():
        raise ValueError('labelled assembly differs from the production start.o')
    symbols = subprocess.check_output(['llvm-nm', '-an', labelled], text=True)
    labels = {name: int(addr, 16) for addr, name in re.findall(r'^(\w+) t (L\w+)$', symbols, re.M)}
    asm = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--no-show-raw-insn', labelled], text=True)
    clear = re.search(r'^\s*([0-9a-f]+):\s+mov\s+x0, #0x0\n\s*[0-9a-f]+:\s+mov\s+x1, x25$', asm, re.M)
    header = re.search(r'^\s*([0-9a-f]+):\s+adrp\s+x0, __mh_execute_header@PAGE\n'
                       r'\s*[0-9a-f]+:\s+add\s+x0, x0, __mh_execute_header@PAGEOFF\n'
                       r'\s*([0-9a-f]+):\s+ldr\s+w1, \[x0, #0x18\]', asm, re.M)
    if not clear or not header:
        raise ValueError('missing bootstrap clear or Mach header reference in start.o')
    pool_size = int(re.search(r'^#define BOOTSTRAP_TABLE_BYTES (\d+)$', (gen / 'assym.s').read_text(), re.M)[1])
    return code, (int(clear[1], 16), int(header[1], 16)), labels, pool_size, int(header[2], 16)


def verify_tables(data, physical, virtual, size, header_offset):
    # Reconstruct both roots and every expected 2 MiB leaf. All other entries must be zero.
    expected = bytearray(len(data))
    used = {POOL, POOL + PAGE}
    for root, base in ((0, physical), (PAGE, virtual)):
        for offset in range(header_offset & -BLOCK, size, BLOCK):
            va = base + offset
            slot = root + 8 * ((va >> 30) & 511)
            entry, = struct.unpack_from('<Q', data, slot)
            child = entry & ~4095
            if not POOL + 2 * PAGE <= child < POOL + len(data) or entry != (child | 3):
                raise ValueError('L1 descriptor does not reference a table in the reserved pool')
            if expected[slot:slot + 8] == bytes(8):
                if child in used:
                    raise ValueError('two L1 entries share an L2 page')
                used.add(child)
                struct.pack_into('<Q', expected, slot, entry)
            # The board uses outer-shareable normal memory, AF and EL0 execute-never.
            leaf = (physical + offset) | (1 << 54) | 0x601
            struct.pack_into('<Q', expected, child - POOL + 8 * ((va >> 21) & 511), leaf)
    if expected != data:
        raise ValueError('bootstrap mappings or unused table entries differ from the handoff')
    return len(used)


def run_case(code, clear, labels, pool_size, header_load, physical, virtual, size, header_offset, *,
             invalid=False, member=None):
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.mem_map(CODE, (len(code) + PAGE - 1) & -PAGE, UC_PROT_READ | UC_PROT_EXEC)
    cpu.mem_write(CODE, code)
    cpu.mem_map(POOL, pool_size, UC_PROT_READ | UC_PROT_WRITE)
    cpu.mem_write(POOL, bytes([0xa5]) * pool_size)
    cpu.reg_write(UC_ARM64_REG_X25, POOL)
    cpu.emu_start(CODE + clear[0], CODE + clear[1], count=1000000)
    if cpu.reg_read(UC_ARM64_REG_PC) != CODE + clear[1] or any(cpu.mem_read(POOL, pool_size)):
        raise ValueError('assembly did not clear the complete pool')
    start = labels['Lkernelcache_base_found']
    header_pa = physical + header_offset
    if member is not None:
        # Supply the relocated Mach header address normally computed by ADRP/ADD.
        # Execute the production fileset flag, first segment and slide calculation.
        address, contents = member
        header_pa = physical + (address - virtual)
        page = header_pa & -PAGE
        cpu.mem_map(page, (header_pa - page + len(contents) + PAGE - 1) & -PAGE, UC_PROT_READ)
        cpu.mem_write(header_pa, contents)
        start = header_load
    for reg, value in ((UC_ARM64_REG_X0, header_pa), (UC_ARM64_REG_X22, virtual),
                       (UC_ARM64_REG_X23, physical), (UC_ARM64_REG_X24, size)):
        cpu.reg_write(reg, value)
    target = labels['Lbootstrap_window_invalid' if invalid else 'Lbootstrap_tables_ready']
    cpu.emu_start(CODE + start, CODE + target, count=1000000)
    if cpu.reg_read(UC_ARM64_REG_PC) != CODE + target:
        raise ValueError('unexpected bootstrap mapping outcome')
    if invalid:
        if any(cpu.mem_read(POOL, pool_size)):
            raise ValueError('invalid geometry installed bootstrap mappings')
        return
    pages = verify_tables(cpu.mem_read(POOL, pool_size), physical, virtual, size, header_offset)
    print(f'PASS: {size >> 20} MiB, header offset {header_offset:#x}, {pages}/{pool_size // PAGE} pages')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True, help='assembled Darwin 24 kernel build tree')
    parser.add_argument('--kernelcache', type=Path, help='also execute the fileset header lookup with the 22H384 donor')
    parser.add_argument('--trust-cache', type=Path, help='include the protected prefix for this static trust cache')
    args = parser.parse_args()
    if args.trust_cache and not args.kernelcache:
        parser.error('--trust-cache requires --kernelcache')
    with tempfile.TemporaryDirectory() as directory:
        compiled = bootstrap_code(args.tree.resolve(), Path(directory))
    for window in (256 << 20, 4 * GIB, 8 * GIB):
        run_case(*compiled, 0x980000000, 0xfffffff000000000, window, 0)
        run_case(*compiled, 0x980200000, 0xfffffff03fe00000, window, 0)
        run_case(*compiled, 0x980200000, 0xfffffff03fe00000, window, 32 << 20)
        # 22H384 loads the first segment at 0xfffffff007004000. Check the
        # first and last partial header blocks and an L1 boundary crossing.
        run_case(*compiled, 0x980000000, 0xfffffff007000000, window, 0x4000)
        run_case(*compiled, 0x9bfe00000, 0xfffffff03fe00000, window, BLOCK + PAGE)
        run_case(*compiled, 0x980000000, 0xfffffff007000000, window, window - PAGE)
    for pa, va, size, offset in ((0x980004000, 0xfffffff007004000, 4 * GIB, 0),
                                 (0x980000000, 0xfffffff007004000, 4 * GIB, 0),
                                 (0x980000000, 0xfffffff007000000, 4 * GIB - PAGE, 0),
                                 (0x980000000, 0xfffffff007000000, 0, 0),
                                 (0x980000000, 0xfffffff007000000, 4 * GIB, -PAGE),
                                 (0x980000000, 0xfffffff007000000, 4 * GIB, 4 * GIB)):
        run_case(*compiled, pa, va, size, offset, invalid=True)
    print('PASS: six invalid handoffs stopped before installing any mappings')
    if args.kernelcache:
        sys.path.insert(0, str(args.tree.resolve() / 'kits/XnuPrelink'))
        from kc_image import Image
        data = args.kernelcache.read_bytes()
        image = Image(data)
        address, offset = image.entries['com.apple.kernel']
        assert image.base == 0xfffffff007004000 and address > image.base
        assert struct.unpack_from('<I', data, offset + 24)[0] & 0x80000000
        member = (address, data[offset:offset + 104])
        for physical in (0x980000000, 0x9bfe00000):
            run_case(*compiled, physical, image.base & -BLOCK, 4 * GIB, image.base % BLOCK, member=member)
        print('PASS: donor member header selected the collection bootstrap block at both physical bases')
        if args.trust_cache:
            length = args.trust_cache.stat().st_size
            assert 0 < length <= 16 << 20
            cache_start = ((image.base & -0x4000) - length) & -0x4000
            window_base = cache_start & -BLOCK
            for physical in (0x980000000, 0x9bfe00000):
                run_case(*compiled, physical, window_base, 4 * GIB, image.base - window_base, member=member)
            print(f'PASS: {length}-byte static cache, virtual window {window_base:#x}, '
                  f'collection offset {image.base - window_base:#x}')
