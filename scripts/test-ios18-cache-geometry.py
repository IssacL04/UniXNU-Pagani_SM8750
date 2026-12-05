#!/usr/bin/env python3
"""Run the 22H384 cache discovery and whole-cache routines with architectural register inputs."""
import argparse
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from unicorn import Uc, UC_ARCH_ARM64, UC_HOOK_INSN, UC_MODE_ARM
from unicorn import arm64_const as arm


def linked_objects(tree, tmp):
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from kc_image import Image
    objects = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT'
    stub = tmp / 'platform.s'
    stub.write_text("""
.text
.globl _ml_get_topology_info, _ml_get_cpu_number_local, _kprintf
_ml_get_topology_info:
    adrp x0, Ltopology@PAGE
    add x0, x0, Ltopology@PAGEOFF
    ret
_ml_get_cpu_number_local:
    mov w0, #0
_kprintf:
    ret
.data
.align 3
Ltopology: .space 8192
.globl _PAGE_SHIFT_CONST, _vm_cache_geometry_colors
_PAGE_SHIFT_CONST: .long 14
_vm_cache_geometry_colors: .long 0
""")
    subprocess.run(['clang', '-target', 'arm64e-apple-ios18.0', '-c', stub, '-o', tmp / 'platform.o'], check=True)
    lib = tmp / 'cache.dylib'
    subprocess.run(['ld64.lld', '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0',
                    '-dylib', '-undefined', 'dynamic_lookup', '-o', lib, tmp / 'platform.o',
                    *[objects / name for name in ('cpuid.o', 'machine_cpuid.o', 'caches_asm.o')]], check=True)
    return Image(lib.read_bytes())


class Cache:
    def __init__(self, image, extended, types, levels, *, loc, louis):
        self.extended = extended
        self.levels = levels  # CSSELR -> (sets, ways, line bytes)
        self.types = types
        self.clidr = sum(t << (3 * level) for level, t in enumerate(types)) | loc << 24 | louis << 21
        self.selected = None
        self.operations = []
        self.cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.cpu.ctl_set_cpu_model(arm.UC_CPU_ARM64_MAX)
        self.symbols = {name: va for va, names in image.symbols().items() for name in names}
        for s in image.segments:
            if s['size'] and s['name'] != '__PAGEZERO':
                self.cpu.mem_map(s['va'], (s['size'] + 4095) & ~4095)
                self.cpu.mem_write(s['va'], image.data[s['fileoff']:s['fileoff'] + s['filesize']])
        self.cpu.mem_map(0x2000000, 0x10000)
        self.cpu.reg_write(arm.UC_ARM64_REG_SP, 0x200f000)
        for insn, hook in ((arm.UC_ARM64_INS_MRS, self.read), (arm.UC_ARM64_INS_MSR, self.select),
                           (arm.UC_ARM64_INS_SYS, self.maintain)):
            self.cpu.hook_add(UC_HOOK_INSN, hook, None, 1, 0, insn)

    def read(self, cpu, dst, reg, _):
        key = reg.op1, reg.crn, reg.crm, reg.op2
        if key == (1, 0, 0, 1):  # CLIDR_EL1
            value = self.clidr
        elif key == (0, 0, 7, 2):  # ID_AA64MMFR2_EL1
            value = int(self.extended) << 20
        elif key == (1, 0, 0, 0):  # CCSIDR_EL1
            sets, ways, line = self.levels[self.selected]
            value = (sets - 1) << (32 if self.extended else 13) | (ways - 1) << 3 | (line.bit_length() - 5)
        else:
            raise AssertionError(f'unexpected register read {key}')
        cpu.reg_write(dst, value)
        return 1

    def select(self, cpu, src, reg, _):
        assert (reg.op1, reg.crn, reg.crm, reg.op2) == (2, 0, 0, 0)
        self.selected = cpu.reg_read(src)
        assert self.selected in self.levels
        return 1

    def maintain(self, cpu, src, reg, _):
        assert (reg.op1, reg.crn, reg.op2) == (0, 7, 2)
        self.operations.append((reg.crm, cpu.reg_read(src)))  # DC CSW or CISW
        return 1

    def call(self, name, count=1000):
        end = 0x2000000
        self.cpu.reg_write(arm.UC_ARM64_REG_LR, end)
        self.cpu.emu_start(self.symbols['_' + name], end, count=count)
        assert self.cpu.reg_read(arm.UC_ARM64_REG_PC) == end, name

    def check_walk(self, name, limit, op):
        expected = []
        for level, kind in enumerate(self.types[:limit]):
            if kind == 0:
                break
            if kind == 1:
                continue
            sets, ways, size = self.levels[level * 2]
            shift = 32 - (ways - 1).bit_length()
            expected += [(op, (way << shift) | (index * size) | (level << 1))
                         for way in range(ways) for index in range(sets)]
        self.operations.clear()
        self.call(name, 32 * (len(expected) + 16))
        assert sorted(self.operations) == sorted(expected), (name, len(self.operations), len(expected))
        return len(expected)

    def check_discovery(self):
        self.call('do_cacheid')
        self.call('cache_info')
        ptr = self.cpu.reg_read(arm.UC_ARM64_REG_X0)
        # Darwin's private cache_info_t stores twelve 32-bit fields (arm/cpuid.h).
        valid, unified, icache, _, dcache, _, _, line, ways, outer, bulk, inner = struct.unpack(
            '<12I', self.cpu.mem_read(ptr, 48))
        def size(selector):
            n, w, b = self.levels[selector]
            return min(n * w * b, 0xffffffff)
        outer_sel = 4 if len(self.types) > 2 and self.types[2] == 4 else 2
        has_outer = outer_sel in self.levels
        assert valid == 1 and unified == (self.types[0] == 4)
        assert (icache, dcache, inner) == (size(0 if unified else 1), size(0), size(0))
        sets, assoc, width = self.levels[outer_sel if has_outer else 0]
        assert (ways, line) == (assoc, width)
        assert (outer, bulk) == ((size(outer_sel), size(outer_sel)) if has_outer else (0, size(0)))
        if has_outer:
            colors, = struct.unpack('<I', self.cpu.mem_read(self.symbols['_vm_cache_geometry_colors'], 4))
            assert colors == sets * width >> 14


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', required=True, type=Path)
    with tempfile.TemporaryDirectory() as directory:
        image = linked_objects(parser.parse_args().tree.resolve(), Path(directory))
    checked = 0
    for extended in (False, True):
        for types, levels, loc, louis in (
                ([4], {0: (1, 1, 64)}, 0, 0),
                ([3, 3], {0: (11, 3, 64), 1: (7, 2, 32), 2: (17, 5, 128)}, 2, 1),
                ([3, 4, 4], {0: (8, 4, 64), 1: (16, 2, 64), 2: (11, 6, 64), 4: (19, 12, 128)}, 2, 0)):
            cache = Cache(image, extended, types, levels, loc=loc, louis=louis)
            cache.check_discovery()
            for name, limit, op in (('CleanPoC_Dcache', loc, 10), ('CleanPoU_Dcache', louis, 10),
                                    ('FlushPoC_Dcache', loc, 14), ('FlushPoU_Dcache', louis, 14),
                                    ('Flush_Dcache', 7, 14)):
                checked += cache.check_walk(name, limit, op)
        # An instruction-only level has no data-cache selector.
        cache = Cache(image, extended, [1, 4], {2: (3, 1, 64)}, loc=2, louis=0)
        checked += cache.check_walk('Flush_Dcache', 7, 14)
    # The old decoder reported 256 and 512 bytes for these CCIDX descriptors,
    # and visited 12 of the 33,280 lines in the full flush.
    cache = Cache(image, True, [4, 4], {0: (128, 4, 64), 2: (4096, 8, 64)}, loc=2, louis=1)
    cache.check_discovery()
    checked += cache.check_walk('Flush_Dcache', 7, 14)
    print('PASS: 32 KiB L1D and 2 MiB L2 discovered, all 33,280 set/way operands visited once')
    for sets, ways in ((65537, 3), (17, 1025), (65537, 1025)):
        cache = Cache(image, True, [4, 4], {0: (11, 3, 64), 2: (sets, ways, 128)}, loc=2, louis=1)
        cache.check_discovery()
    for sets, ways in ((32769, 1), (1, 1025)):
        cache = Cache(image, True, [4], {0: (sets, ways, 64)}, loc=1, louis=1)
        checked += cache.check_walk('Flush_Dcache', 7, 14)
    print(f'PASS: legacy and CCIDX cache discovery, wide fields and 32-bit size saturation; '
          f'{checked} set/way operands across all five maintenance routines')


if __name__ == '__main__':
    main()
