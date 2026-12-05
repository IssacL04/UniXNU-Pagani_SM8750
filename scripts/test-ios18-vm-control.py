#!/usr/bin/env python3
"""Run the PKX110 reset controls and Darwin copyio instructions on an emulated AArch64 MMU."""
import argparse
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from unicorn import Uc, UcError, UC_ARCH_ARM64, UC_ERR_EXCEPTION, UC_HOOK_INSN, UC_MODE_ARM, UC_TLB_CPU
from unicorn import arm64_const as arm


PAGE, IMAGE = 4096, 0x100000
USER, KERNEL, STACK = 0x300000, 0x310000, 0x320000
PAN, SPAN, EPAN = 1 << 22, 1 << 23, 1 << 57
PAC = (1 << 31) | (1 << 30) | (1 << 27) | (1 << 13)
REQUIRED = PAC | 0x101d  # M, C, SA, SA0, I and all four address authentication enables
SCTLR = (1, 0, 3, 0, 0)  # CP hook tuple order: CRn, CRm, op0, op1, op2


def addresses(disassembly, expression):
    return [IMAGE + int(a, 16) for a in re.findall(r'^\s*([0-9a-f]+):\s+' + expression, disassembly, re.M)]


def linked(tree, tmp):
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from kc_image import Image

    obj = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT'
    path = tmp / 'vm.dylib'
    subprocess.run(['ld64.lld', '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0',
                    '-dylib', '-undefined', 'dynamic_lookup', '-o', path,
                    *[obj / name for name in ('start.o', 'commpage.o', 'copyio.o', 'machine_routines_asm.o')]], check=True)
    image = Image(path.read_bytes())
    symbols = {s: IMAGE + a for a, names in image.symbols().items() for s in names}
    code = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--mattr=+pan,+pauth', '--no-show-raw-insn', path], text=True)
    # Start at MOV64 SCTLR_EL1_DEFAULT (four halfwords) and stop at either exit from the guard.
    feature, = addresses(code, r'mrs\s+x1, ID_AA64MMFR1_EL1\s*$')
    start = feature - 16
    assert set(range(start, feature, 4)) <= set(addresses(code, r'movk\s+x0,'))
    readback, = addresses(code, r'mrs\s+x1, SCTLR_EL1\s*$')
    self_loops = re.findall(r'^\s*([0-9a-f]+):\s+b\s+0x\1$', code, re.M)
    stop = min(IMAGE + int(a, 16) for a in self_loops if IMAGE + int(a, 16) > readback)
    mair_write, = addresses(code, r'msr\s+MAIR_EL1, x0$')
    mair_start = max(pc for pc in addresses(code, r'mov\s+x0, xzr$') if pc < mair_write)
    windows = {}
    for name in ('copyin_atomic64', 'copyout_atomic64'):
        start_c = symbols['_' + name]
        opening = min(pc for pc in addresses(code, r'msr\s+PAN, #0x0$') if start_c <= pc)
        closing = min(pc for pc in addresses(code, r'msr\s+PAN, #0x1$') if pc > opening)
        # LLVM can print a DTrace alias for the same inner copy routine.
        aliases = image.symbols()[symbols['__' + name] - IMAGE]
        calls = addresses(code, r'bl\s+(?:' + '|'.join(map(re.escape, aliases)) + ')$')
        assert closing - 4 in calls and opening < closing - 4
        windows[name] = (opening, closing + 4)
    return image, symbols, start, stop, windows, (mair_start, mair_write + 4)


class Cpu:
    def __init__(self, data):
        image, self.symbols, self.start, self.stop, self.windows, mair_setup = data
        self.u = u = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        u.ctl_set_cpu_model(arm.UC_CPU_ARM64_MAX)
        u.ctl_set_tlb_mode(UC_TLB_CPU)
        u.mem_map(0x1000, 4 * PAGE)
        u.mem_map(USER, PAGE)
        u.mem_map(KERNEL, PAGE)
        u.mem_map(STACK, PAGE)
        def entry(addr, value):
            u.mem_write(addr, struct.pack('<Q', value))
        # Two L3 tables cover 4 MiB. Map code ROX, data RWNX and one EL0 page.
        def pages(va, size, attributes):
            for addr in range(va, va + size, PAGE):
                entry(0x3000 + (addr // PAGE) * 8, addr | 3 | (1 << 10) | attributes)

        entry(0x1000, 0x2003)
        entry(0x2000, 0x3003)
        entry(0x2008, 0x4003)
        nx = (1 << 53) | (1 << 54)
        for s in image.segments:
            if s['size'] and s['name'] != '__PAGEZERO':
                va = IMAGE + s['va']
                assert va + s['size'] < USER
                u.mem_map(va, (s['size'] + PAGE - 1) & -PAGE)
                u.mem_write(va, image.data[s['fileoff']:s['fileoff'] + s['filesize']])
                pages(va, s['size'], (1 << 7) | (1 << 54) if s['name'] == '__TEXT' else nx)
        pages(KERNEL, PAGE, nx)
        pages(STACK, PAGE, nx)
        pages(USER, PAGE, nx | (1 << 6))
        # Model a non-secure AArch64 EL1 with PAC available. The actual Darwin
        # copy routines sign and authenticate their returns inside the PAN window.
        u.cpr_write(3, 6, 1, 1, 0, (3 << 16) | (1 << 10) | 1)    # SCR_EL3.API, APK, RW, NS
        u.cpr_write(3, 4, 1, 1, 0, (3 << 40) | (1 << 31))        # HCR_EL2.API, APK, RW
        u.cpr_write(3, 0, 2, 0, 0, 0x1000)  # TTBR0_EL1
        u.cpr_write(3, 0, 2, 0, 2, 25 | (25 << 16) | (2 << 30) | (2 << 32))
        # Execute common_start's initialization of MAIR_EL1 on the emulated CPU.
        u.emu_start(*mair_setup, count=32)
        assert u.reg_read(arm.UC_ARM64_REG_PC) == mair_setup[1]
        mair = u.cpr_read(3, 0, 10, 2, 0)
        assert [mair >> (8 * i) & 255 for i in (0, 1, 3)] == [0xff, 0x44, 0x00]
        self.baseline = self.symbols['_arm64_native_pan_level']

    def model_controls(self, level, flip=0, clear_pan=False):
        self.writes = []
        def write(cpu, reg, cp, _):
            if cp[:5] != SCTLR:
                return 0
            self.writes.append(cpu.reg_read(reg))
            return 1
        def read(cpu, reg, cp, _):
            if cp[:5] == (0, 7, 3, 0, 1):  # ID_AA64MMFR1_EL1
                value = level << 20
            elif cp[:5] == SCTLR:
                value = self.writes[-1] ^ flip
            elif cp[:5] == (4, 2, 3, 0, 3) and clear_pan:
                value = 0
            else:
                return 0
            cpu.reg_write(reg, value)
            return 1
        self.u.hook_add(UC_HOOK_INSN, read, None, 1, 0, arm.UC_ARM64_INS_MRS)
        self.u.hook_add(UC_HOOK_INSN, write, None, 1, 0, arm.UC_ARM64_INS_MSR)

    def reset(self, baseline=0, warm=False, accepted=True):
        u = self.u
        u.mem_write(self.baseline, struct.pack('<I', baseline))
        u.reg_write(arm.UC_ARM64_REG_X21, KERNEL if warm else 0)
        target = self.stop + 4 if accepted else self.stop
        u.emu_start(self.start, target, count=65)
        assert u.reg_read(arm.UC_ARM64_REG_PC) == target
        return struct.unpack('<I', u.mem_read(self.baseline, 4))[0]

    def memory(self):
        u = self.u
        # This run uses the emulator's real ID, control registers, PAN and page tables.
        level = (u.cpr_read(3, 0, 0, 7, 1) >> 20) & 15
        assert self.reset() == level
        sctlr = u.cpr_read(3, 0, 1, 0, 0)
        assert sctlr & REQUIRED == REQUIRED and not sctlr & SPAN
        assert bool(sctlr & EPAN) == (level == 3) and u.reg_read(arm.UC_ARM64_REG_PSTATE) & PAN
        u.reg_write(arm.UC_ARM64_REG_SP, STACK + PAGE)
        for name, src, dst in [('copyin_atomic64', USER, KERNEL), ('copyout_atomic64', KERNEL, USER)]:
            # Use the actual assembly load/store at the same VA with PAN enabled first.
            asm = self.symbols['__' + name]
            pattern = 0xf9400008 if name == 'copyin_atomic64' else 0xf9000020  # ldr x8,[x0] or str x0,[x1]
            words = struct.unpack('<16I', u.mem_read(asm, 64))
            access = asm + 4 * words.index(pattern)
            u.reg_write(arm.UC_ARM64_REG_X0, src)
            u.reg_write(arm.UC_ARM64_REG_X1, dst)
            try:
                u.emu_start(access, access + 4, count=1)
            except UcError as exc:
                assert exc.errno == UC_ERR_EXCEPTION and u.reg_read(arm.UC_ARM64_REG_PC) == access
            else:
                raise AssertionError(f'{name}: unguarded EL1 access to user page succeeded')
            value = 0x1234aabbccdd7654
            u.mem_write(dst, bytes(8))
            u.mem_write(src, struct.pack('<Q', value))
            u.reg_write(arm.UC_ARM64_REG_X19, dst if name == 'copyin_atomic64' else value)
            begin, end = self.windows[name]
            u.emu_start(begin, end, count=35)
            assert u.reg_read(arm.UC_ARM64_REG_PC) == end and u.reg_read(arm.UC_ARM64_REG_X0) == 0
            assert u.mem_read(dst, 8) == struct.pack('<Q', value)
            assert u.reg_read(arm.UC_ARM64_REG_PSTATE) & PAN


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        data = linked(args.tree.resolve(), Path(temp))
    for level in range(16):
        for previous in (None, 0, 1, 2, 3):
            warm, baseline = previous is not None, previous or 0
            accepted = 1 <= level <= 3 and (not warm or 1 <= baseline <= level)
            cpu = Cpu(data)
            cpu.model_controls(level)
            stored = cpu.reset(baseline, warm, accepted)
            assert stored == (level if accepted and not warm else baseline)
            assert len(cpu.writes) == int(accepted)
            if accepted:
                requested, = cpu.writes
                assert bool(requested & EPAN) == (stored == 3) and requested & REQUIRED == REQUIRED
    for mask in [1 << bit for bit in (0, 2, 3, 4, 12, 13, 23, 24, 25, 27, 30, 31, 57)]:
        cpu = Cpu(data)
        cpu.model_controls(3, flip=mask)
        cpu.reset(accepted=False)
    cpu = Cpu(data)
    cpu.model_controls(2, clear_pan=True)
    cpu.reset(accepted=False)
    cpu = Cpu(data)
    cpu.model_controls(2, flip=1 << 17)  # outside the platform contract
    cpu.reset()
    Cpu(data).memory()
    print('PASS: compiled XNU reset code programs MAIR slots 0/1/3 as write-back RAM, Normal NC framebuffer and Device-nGnRnE')
    print('PASS: 80 cold and warm PAN capability combinations and 14 failed control readbacks')
    print('PASS: emulated EL1 page tables reject direct user-page reads/writes with PAN set; '
          'Darwin copyin/copyout windows transfer the value and restore PAN')


if __name__ == '__main__':
    main()
