#!/usr/bin/env python3
"""Run the Darwin 24 platform archive's haltRestart in Unicorn with a returning PSCI firmware model."""
import argparse
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from unicorn import Uc, UC_ARCH_ARM64, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm64_const import (UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0,
                                 UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_CPU_ARM64_MAX)

CODE, STATE, RETURN = 0x400000, 0x800000, 0x900000
ARGS = (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3)
METHOD = '__ZN13ArmDTPlatform11haltRestartEj'


def output(*command):
    return subprocess.check_output(command, text=True)


def load_platform(tree, temp):
    obj = temp / 'ArmDTPlatform.o'
    obj.write_bytes(subprocess.check_output(['llvm-ar', 'p', tree / 'build/armdt-platform/libArmDTPlatform.a', obj.name]))
    section = temp / 'text.bin'
    subprocess.run(['llvm-objcopy', '--dump-section', f'__TEXT,__text={section}', obj, temp / 'copy.o'], check=True)
    text = section.read_bytes()
    symbols = {name: int(at, 16) for at, name in re.findall(r'^([0-9a-f]+) [Tt] (\S+)$', output('llvm-nm', obj), re.M)}
    disassembly = output('llvm-objdump', '-dr', f'--disassemble-symbols={METHOD}', obj)
    hooks = {int(at, 16): name for at, name in re.findall(r'(\w+):\s+ARM64_RELOC_BRANCH26\s+(_ramoops_log_\w+)', disassembly)}
    inherited = {int(at, 16) for at in re.findall(r'(\w+):\s+ARM64_RELOC_GOT_LOAD_PAGE21\s+__ZTV18IODTPlatformExpert', disassembly)}
    if set(hooks.values()) != {'_ramoops_log_restart', '_ramoops_log_power_off'} or not inherited:
        raise ValueError('expected the log calls and the inherited platform handler in haltRestart')
    offsets = []
    for member in ('haltMode', 'haltConduit'):
        dwarf = output('llvm-dwarfdump', '--name=' + member, obj)
        offset, = re.findall(r'DW_AT_data_member_location\s+\((0x[0-9a-f]+)\)', dwarf)
        offsets.append(int(offset, 16))
    enum = output('llvm-dwarfdump', '--name=PsciConduit', '--show-children', obj)
    conduits = {name: int(value) for name, value in re.findall(r'DW_AT_name\s+\("(\w+)"\)\s+DW_AT_const_value\s+\((\d+)\)', enum)}
    return text, symbols, hooks, inherited, offsets, conduits


def check(platform, mode, request, conduit, expected):
    text, symbols, hooks, inherited, offsets, conduits = platform
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.ctl_set_cpu_model(UC_CPU_ARM64_MAX)
    cpu.mem_map(CODE, (len(text) + 4095) & ~4095)
    cpu.mem_write(CODE, text)
    cpu.mem_map(STATE, 8192)
    for offset, value in zip(offsets, (mode, conduits[conduit]), strict=True):
        cpu.mem_write(STATE + offset, struct.pack('<I', value))
    cpu.reg_write(UC_ARM64_REG_SP, STATE + 8192)
    cpu.reg_write(UC_ARM64_REG_LR, RETURN)
    for reg, value in zip(ARGS, (STATE, request, 1234, 5678), strict=True):
        cpu.reg_write(reg, value)
    events = []

    def observe(uc, pc, size, _):
        at = pc - CODE
        if at in inherited:
            events.append('inherit')
            uc.emu_stop()
        elif at in hooks:
            # Resolve only the two ordinary external branches to the archive's own weak log functions.
            symbol = hooks[at]
            events.append(symbol)
            uc.reg_write(UC_ARM64_REG_LR, pc + 4)
            uc.reg_write(UC_ARM64_REG_PC, CODE + symbols[symbol])
        else:
            opcode = int.from_bytes(text[at:at + size], 'little')
            if opcode in (0xd4000003, 0xd4000002):  # SMC #0, HVC #0
                events.append(('smc' if opcode == 0xd4000003 else 'hvc', *(uc.reg_read(reg) for reg in ARGS)))
                uc.reg_write(UC_ARM64_REG_X0, 0)  # even an unexpected firmware success return is a failed shutdown
                uc.reg_write(UC_ARM64_REG_PC, pc + size)

    cpu.hook_add(UC_HOOK_CODE, observe)
    cpu.emu_start(CODE + symbols[METHOD], RETURN, count=512)
    if events != expected:
        raise ValueError(f'mode {mode}, request {request}, {conduit}: {events} != {expected}')
    if expected != ['inherit'] and (cpu.reg_read(UC_ARM64_REG_PC) != RETURN or cpu.reg_read(UC_ARM64_REG_X0) & 0xffffffff != 0xffffffff):
        raise ValueError('a returning firmware call must report failure to PEHaltRestartInternal')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    with tempfile.TemporaryDirectory() as work:
        platform = load_platform(parser.parse_args().tree, Path(work))
    count = 0
    for mode in (0, 1, 2, 3):
        for request in range(8):
            for conduit in ('unavailable', 'smc', 'hvc'):
                if mode in (1, 2) and request in (0, 1, 3, 4):
                    off = mode == 1 and request in (0, 3)
                    events = ['_ramoops_log_power_off' if off else '_ramoops_log_restart']
                    if conduit != 'unavailable':
                        events.append((conduit, 0x84000008 if off else 0x84000009, 0, 0, 0))
                else:
                    events = ['inherit']
                check(platform, mode, request, conduit, events)
                count += 1
    print(f'PASS: {count} compiled haltRestart paths including shutdown, restart, panic, missing conduit and firmware return')
