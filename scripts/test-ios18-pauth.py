#!/usr/bin/env python3
"""Run the Darwin 24 PAC feature checks from the reset and commpage objects."""
import argparse
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from unicorn import Uc, UC_ARCH_ARM64, UC_HOOK_INSN, UC_MODE_ARM
from unicorn import arm64_const as arm


BASE = 0x100000
FLAGS = ('PAuth', 'PAuth2', 'FPAC', 'FPACCOMBINE', 'PACIMP')
PAUTH, GPI = 1 << 51, 1 << 47


def fixture(tree, work):
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from kc_image import Image

    objects = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT'
    # Give the actual feature-reporting code its five writable sysctl globals.
    asm = work / 'flags.s'
    asm.write_text('.data\n.p2align 2\n' + ''.join(
        f'.globl _gARM_FEAT_{name}\n_gARM_FEAT_{name}: .long 0\n' for name in FLAGS))
    subprocess.run(['clang', '-target', 'arm64e-apple-ios18.0', '-c', asm, '-o', work / 'flags.o'], check=True)
    lib = work / 'features.dylib'
    subprocess.run(['ld64.lld', '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0',
                    '-dylib', '-undefined', 'dynamic_lookup', '-o', lib,
                    objects / 'start.o', objects / 'commpage.o', work / 'flags.o'], check=True)
    image = Image(lib.read_bytes())
    symbols = {name: BASE + va for va, names in image.symbols().items() for name in names}
    code = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--no-show-raw-insn', lib], text=True)

    def reads(register):
        return [int(m, 16) for m in re.findall(r'^\s*([\da-f]+):\s+mrs\s+x\d+, ' + register + '$', code, re.M)]

    reset, report = reads('ID_AA64ISAR1_EL1')
    _, end = reads('ID_AA64ISAR2_EL1')
    loops = [int(m, 16) for m in re.findall(r'^\s*([\da-f]+):\s+b\s+0x\1$', code, re.M)]
    incompatible = next(address for address in loops if reset < address < report)
    bits = re.search(r'^\s*[\da-f]+:\s+orr\s+(x\d+), \1, #' + hex(PAUTH) + '$', code, re.M)
    if not bits:
        raise ValueError('cannot identify the register holding the commpage PAuth capability bit')
    return image, symbols, (BASE + reset, BASE + incompatible, BASE + incompatible + 4,
                            BASE + report, BASE + end), getattr(arm, 'UC_ARM64_REG_' + bits[1].upper())


class Cpu:
    def __init__(self, image, symbols, limits, bits):
        self.cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.cpu.ctl_set_cpu_model(arm.UC_CPU_ARM64_MAX)
        for s in image.segments:
            if s['size'] and s['name'] != '__PAGEZERO':
                self.cpu.mem_map(BASE + s['va'], (s['size'] + 4095) & ~4095)
                self.cpu.mem_write(BASE + s['va'], image.data[s['fileoff']:s['fileoff'] + s['filesize']])
        self.symbols = symbols
        self.start, self.stop, self.ready, self.report, self.end = limits
        self.bits = bits
        self.profile = symbols['_arm64_native_pac_cpu_features']
        self.cpu.hook_add(UC_HOOK_INSN, self.read_register, None, 1, 0, arm.UC_ARM64_INS_MRS)

    def read_register(self, cpu, target, reg, _):
        key = (reg.op0, reg.op1, reg.crn, reg.crm, reg.op2)
        values = {(3, 0, 0, 6, 1): self.isar1, (3, 0, 0, 6, 2): self.isar2, (3, 0, 1, 0, 0): 0}
        cpu.reg_write(target, values[key])
        return 1

    def reset(self, isar1, isar2, *, warm=False, compatible=True):
        self.isar1, self.isar2 = isar1, isar2
        self.cpu.reg_write(arm.UC_ARM64_REG_X21, 0x800000 if warm else 0)
        old = bytes(self.cpu.mem_read(self.profile, 8))
        target = self.ready if compatible else self.stop
        self.cpu.emu_start(self.start, target, count=80)
        assert self.cpu.reg_read(arm.UC_ARM64_REG_PC) == target, (hex(isar1), hex(isar2), warm)
        expected = struct.pack('<II', isar1 & 0xff000ff0, isar2 & 0x0f00ff00) if compatible and not warm else old
        assert self.cpu.mem_read(self.profile, 8) == expected

    def check_report(self, level, imp_generic):
        expected = (level >= 1, level >= 3, level >= 4, level >= 5, imp_generic)
        self.cpu.emu_start(self.report, self.end, count=180)
        assert self.cpu.reg_read(arm.UC_ARM64_REG_PC) == self.end
        actual = tuple(struct.unpack('<I', self.cpu.mem_read(self.symbols['_gARM_FEAT_' + name], 4))[0] for name in FLAGS)
        assert actual == expected, (level, imp_generic, actual)
        assert (self.cpu.reg_read(self.bits) & (PAUTH | GPI)) == (PAUTH | (GPI if imp_generic else 0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        data = fixture(args.tree.resolve(), Path(directory))
    for addr in ('APA', 'API', 'APA3'):
        for generic in ('GPA', 'GPI', 'GPA3'):
            for level in range(1, 7):
                f1 = (level << {'APA': 4, 'API': 8}[addr]) if addr != 'APA3' else 0
                if generic != 'GPA3':
                    f1 |= 1 << {'GPA': 24, 'GPI': 28}[generic]
                f2 = (level << 12 if addr == 'APA3' else 0) | (1 << 8 if generic == 'GPA3' else 0)
                cpu = Cpu(*data)
                cpu.reset(f1, f2)
                cpu.check_report(level, generic == 'GPI')
                for core in range(1, 8):
                    cpu.reset(f1 | core << 44, f2 | core << 32, warm=True)
    print('PASS: 54 address level/algorithm and generic algorithm combinations, 378 secondary/resume checks')
    cpu = Cpu(*data)
    for f1, f2 in ((0, 0), (1 << 4, 0), (1 << 24, 0), (0, 1 << 8), (0, 1 << 12)):
        cpu.reset(f1, f2, compatible=False)
    f1, f2 = (1 << 24) | (3 << 4), 1 << 24
    cpu.reset(f1, f2, warm=True, compatible=False)
    cpu.reset(f1, f2)
    for peer1, peer2 in ((f1, 0), (f1 + (1 << 4), f2), ((1 << 24) | (3 << 8), f2),
                         ((1 << 28) | (3 << 4), f2), (1 << 24, f2 | (3 << 12)), (3 << 4, f2 | (1 << 8))):
        cpu.reset(peer1, peer2, warm=True, compatible=False)
    print('PASS: missing address/generic PAC, uninitialized baseline and six cross-core format mismatches rejected')


if __name__ == '__main__':
    main()
