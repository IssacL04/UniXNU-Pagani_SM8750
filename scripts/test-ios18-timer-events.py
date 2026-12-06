#!/usr/bin/env python3
"""Exercise the Darwin 24 platform clock and WFE selector with the PKX110 ADT."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess
import sys
import tempfile
import tomllib

from unicorn import Uc, UcError, UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INSN, UC_MODE_ARM
from unicorn import arm64_const as arm
from unixnu import cli, devicetree, ipsw
from unixnu.config import Context


# Unicorn reports system registers as CRn, CRm, op0, op1, op2.
COUNTER = (14, 0, 3, 3, 2)
CONTROL = (14, 1, 3, 0, 0)
FREQUENCY = (14, 0, 3, 3, 0)
MMFR0 = (0, 7, 3, 0, 0)
SCALE = 1 << 17
TIMER_ACCESS = 3 << 8
PAGE = 4096


def link_objects(tree, output):
    from kc_image import Image
    base = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837'
    kernel = base / 'osfmk/DEVELOPMENT'
    platform = base / 'pexpert/DEVELOPMENT'
    linker = Path(os.environ.get('UNIXNU_TOOLCHAIN', '/opt/unixnu-linux')) / 'CommandLineTools/usr/bin/ld'
    compile_command = runpy.run_path(str(tree / 'scripts/build-arm-platform.py'))['compile_command']
    record = json.loads((kernel / 'machine_routines.o.json').read_text().strip().rstrip(','))
    layout = output.parent / 'layout.o'
    source = Path(__file__).resolve().parent / 'fixtures/ios18-timer-layout.c'
    subprocess.run([*compile_command(record, source, layout), '-Wno-missing-include-dirs',
                    '-Wno-documentation', '-Wno-unsafe-buffer-usage'], cwd=record['directory'], check=True)
    subprocess.run([linker, '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0', '-kext',
                    '-undefined', 'dynamic_lookup', '-o', output, layout,
                    *(kernel / (n + '.o') for n in ('machine_routines', 'loose_ends', 'bcopy', 'bzero',
                                                    'strnlen', 'strncmp', 'subrs', 'commpage', 'data')),
                    *(platform / (n + '.o') for n in ('pe_identify_machine', 'pe_init', 'pe_bootargs',
                                                      'bootargs', 'device_tree')),
                    base / 'libkern/DEVELOPMENT/stack_protector.o'], check=True)
    asm = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--no-show-raw-insn', kernel / 'arm_init.o'],
                                  text=True)
    functions = dict(re.findall(r'^(_\w+):\n((?:[ \t]+[^\n]+\n)+)', asm, re.M))
    calls = re.findall(r'\bbl\s+(_\w+)', functions['_arm_init'])
    assert calls.index('_PE_init_platform') < calls.index('_wfe_timeout_configure') < calls.index('_wfe_timeout_init')
    for entry in ('_arm_init_cpu', '_arm_init_idle_cpu'):
        assert '_wfe_timeout_init' in functions[entry]
    return Image(output.read_bytes())


class Timer:
    def __init__(self, image, adt):
        self.cpu = u = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        u.ctl_set_cpu_model(arm.UC_CPU_ARM64_MAX)
        for s in image.segments:
            if s['size']:
                u.mem_map(s['va'], (s['size'] + PAGE - 1) & -PAGE)
                u.mem_write(s['va'], image.data[s['fileoff']:s['fileoff'] + s['filesize']])
        self.symbols = {name: addr for addr, names in image.symbols().items() for name in names}
        self.stop = (max(s['va'] + s['size'] for s in image.segments) + PAGE - 1) & -PAGE
        self.args = self.stop + 8 * PAGE
        dt = self.args + PAGE
        u.mem_map(self.stop, dt - self.stop + ((len(adt) + PAGE - 1) & -PAGE))
        u.mem_write(dt, adt)
        # DARWIN_BOOT_ARGS.DeviceTree, DeviceTreeLength and CommandLine from BootArgs.h.
        u.mem_write(self.args + 0x60, struct.pack('<QI', dt, len(adt)))
        u.reg_write(arm.UC_ARM64_REG_SP, self.args)
        u.cpr_write(3, 6, 1, 1, 0, (3 << 16) | (1 << 10) | 1)
        u.cpr_write(3, 4, 1, 1, 0, (3 << 40) | (1 << 31))
        u.cpr_write(3, 0, 1, 0, 0, (1 << 31) | (1 << 30) | (1 << 27) | (1 << 13))
        self.registers = {CONTROL: 0, MMFR0: 0, FREQUENCY: 19200000}
        self.writes = []
        self.sample_counter = None
        u.hook_add(UC_HOOK_INSN, self.read, None, 1, 0, arm.UC_ARM64_INS_MRS)
        u.hook_add(UC_HOOK_INSN, self.write, None, 1, 0, arm.UC_ARM64_INS_MSR)

        # Run the production handoff through SecureDTInit and stop at clock identification.
        u.reg_write(arm.UC_ARM64_REG_X0, 0)
        u.reg_write(arm.UC_ARM64_REG_X1, self.args)
        target = self.symbols['_pe_identify_machine']
        u.emu_start(self.symbols['_PE_init_platform'], target, count=1000000)
        assert u.reg_read(arm.UC_ARM64_REG_PC) == target
        u.reg_write(arm.UC_ARM64_REG_SP, self.args)

    def read(self, cpu, reg, cp, _):
        if cp[:5] == COUNTER and self.sample_counter:
            cpu.reg_write(reg, self.sample_counter())
            return 1
        if cp[:5] not in self.registers:
            return 0
        cpu.reg_write(reg, self.registers[cp[:5]])
        return 1

    def write(self, cpu, reg, cp, _):
        if cp[:5] != CONTROL:
            return 0
        value = cpu.reg_read(reg)
        self.registers[CONTROL] = value
        self.writes.append(value)
        return 1

    def call(self, name, *args):
        for i, arg in enumerate(args):
            self.cpu.reg_write(getattr(arm, f'UC_ARM64_REG_X{i}'), arg)
        self.cpu.reg_write(arm.UC_ARM64_REG_LR, self.stop)
        # Unicorn implements its end address as WFI, which can trap at EL0.
        hook = self.cpu.hook_add(UC_HOOK_CODE, lambda uc, *_: uc.emu_stop(), begin=self.stop, end=self.stop)
        try:
            self.cpu.emu_start(self.symbols[name], 0, count=1000000)
        except UcError as error:
            pc = self.cpu.reg_read(arm.UC_ARM64_REG_PC)
            raise RuntimeError(f'{name}: PC {pc:#x}') from error
        finally:
            self.cpu.hook_del(hook)
        assert self.cpu.reg_read(arm.UC_ARM64_REG_PC) == self.stop, name
        return self.cpu.reg_read(arm.UC_ARM64_REG_X0)

    def put(self, address, value):
        self.cpu.mem_write(address, struct.pack('<Q', value))

    def configure(self, rate, command):
        self.cpu.mem_write(self.args + 0x6c, command.encode() + b'\0')
        self.registers[FREQUENCY] = rate
        self.call('_pe_identify_machine', self.args)
        self.call('_wfe_timeout_configure')


def check_events(timer, default_args):
    cases = 0
    for hz in (32768, 19200000, 24000000, 0xffffffff):
        for rate in (None, 0, 1, 2, 100, 146, 147, 293, 294, 599999, 600000, 1000000, 2000000):
            command = default_args if rate is None else f'wfe_events_sec={rate}'
            timer.configure(hz, command)
            target = 1000000 if rate is None else max(1, min(rate, 1000000))
            ticks = (hz + target - 1) // target
            index = max(0, (ticks - 1).bit_length() - 1)
            for ecv in (0, 1, 2):
                timer.registers[MMFR0] = ecv << 60
                bit = min(index, 23 if ecv else 15)
                for initial in (0, 0xff, TIMER_ACCESS, SCALE | 0x71, SCALE | TIMER_ACCESS | 0xff,
                                (1 << 19) | 0x155):
                    timer.registers[CONTROL] = initial
                    timer.writes.clear()
                    timer.call('_wfe_timeout_init')
                    expected = initial & ~(SCALE | TIMER_ACCESS | 0xff)
                    expected |= (SCALE | (bit - 8) << 4 if bit > 15 else bit << 4) | 0xf
                    assert timer.writes == [expected], (hz, rate, ecv, hex(initial), timer.writes, hex(expected))
                    timer.call('_wfe_timeout_init')
                    assert timer.writes == [expected, expected]
                    cases += 1
    print(f'PASS: {cases} clock, boot argument, ECV and inherited register combinations; '
          'repeated initialization preserved the selector and kernel ownership of both timers')
    print('PASS: 19.2 MHz default selects counter bit 4 (32 ticks); '
          'cold, secondary and idle-resume XNU objects all call the checked setup')


def load_dyld(device, inputs, work):
    from kc_image import Image
    profile = tomllib.loads((device / 'profiles/os/ios-18.7.11-22H384/profile.toml').read_text())
    wrapper = '094-31934-044.dmg.aea.trustcache'
    data = (inputs / wrapper).read_bytes()
    assert hashlib.sha256(data).hexdigest() == profile['ipsw']['sha256'][wrapper]
    cache = ipsw.im4p_payload(data, expected_type=b'trst')
    assert struct.unpack_from('<I', cache)[0] == 2 and len(cache) == 24 + struct.unpack_from('<I', cache, 20)[0] * 24
    trusted = set(struct.iter_unpack('<20sB3x', cache[24:]))
    audit = runpy.run_path(str(device / 'scripts/check-ios18-root-userspace.py'))
    binary = audit['extract'](inputs / 'OS.raw', 'usr/lib/dyld', work).read_bytes()
    report = audit['check_program'](binary, 7, trusted)
    print(f"PASS: original dyld, {report['verified_pages']} verified code pages, CDHash {report['cdhash']}")
    return Image(binary)


def check_wake(timer, dyld=None):
    u = timer.cpu
    offset = struct.unpack('<4Q', u.mem_read(timer.symbols['_timer_layout'], 32))
    thread = 0x800000
    cpu_data = thread + PAGE
    commpage = offset[3]
    u.mem_map(thread, 2 * PAGE)
    u.mem_map(commpage, PAGE)
    timer.put(thread + offset[0], cpu_data)
    u.cpr_write(3, 0, 13, 0, 4, thread)  # TPIDR_EL1
    timer.put(timer.symbols['_commPagePtr'], commpage)
    timer.put(timer.symbols['_commpage_rw_addr'], commpage)
    clock_base = timer.symbols['_RTClockData'] + offset[2]
    cpu_offset = cpu_data + offset[1]
    mode = timer.call('_user_timebase_type')
    assert mode == 1
    # The user ABI stores the counter access mode immediately after the offset.
    u.mem_write(commpage + 0x90, bytes([mode]))

    names = ['_ml_get_timebase', '_ml_get_speculative_timebase']
    if dyld:
        target, = [va for va, names_at in dyld.symbols().items() if '_mach_absolute_time' in names_at]
        base = target & -PAGE
        dest = thread + 2 * PAGE
        u.mem_map(dest, PAGE)
        u.mem_write(dest, dyld.read(base, PAGE))
        timer.symbols['dyld_mach_absolute_time'] = dest + target - base
        names.append('dyld_mach_absolute_time')

    for name in names:
        for wake in (False, True):
            before, after = 0x100000000, 0x200000000
            timer.put(cpu_offset, before)
            timer.put(clock_base, before)
            timer.call('_commpage_update_timebase')
            assert struct.unpack('<Q', u.mem_read(commpage + 0x88, 8))[0] == before
            samples = []

            def sample():
                if wake and not samples:
                    # A wake publishes a new offset while the reader is interrupted.
                    timer.put(cpu_offset, after)
                    timer.put(commpage + 0x88, after)
                samples.append(11 + len(samples))
                return samples[-1]

            timer.sample_counter = sample
            state = u.reg_read(arm.UC_ARM64_REG_PSTATE)
            if name == 'dyld_mach_absolute_time':
                u.reg_write(arm.UC_ARM64_REG_PSTATE, 0)  # EL0t
            try:
                value = timer.call(name)
            finally:
                u.reg_write(arm.UC_ARM64_REG_PSTATE, state)
                timer.sample_counter = None
            expect = after + 12 if wake else before + 11
            assert (value, len(samples)) == (expect, 2 if wake else 1), (name, wake, hex(value), samples)
    print('PASS: ' + ', '.join(names) + ' read once with a stable offset and retried across a simulated wake')


if __name__ == '__main__':
    device = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', type=Path, help='also execute the original dyld from the 22H384 IPSW inputs')
    args, context_args = parser.parse_known_args()
    ctx = Context(cli.parser().parse_args(['status', '-D', str(device), '--os', '18', *context_args]))
    dtb = devicetree.compile_hardware(ctx)
    adt = devicetree.generate(dtb, ctx.board, unique_chip_id='123456789abcdef', trust=True)
    sys.path.insert(0, str(ctx.tree / 'kits/XnuPrelink'))
    with tempfile.TemporaryDirectory() as tmp:
        image = link_objects(ctx.tree, Path(tmp) / 'timer')
        timer = Timer(image, adt)
        check_events(timer, ' '.join(ctx.board['payload']['kernel_args']))
        check_wake(timer, load_dyld(device, args.inputs, Path(tmp)) if args.inputs else None)
