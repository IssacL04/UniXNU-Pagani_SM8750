#!/usr/bin/env python3
"""Exercise PKX110 reset, task creation and exception key switches from the Darwin 24 build."""
import argparse
import json
from pathlib import Path
import os
import re
import runpy
import secrets
import struct
import subprocess
import sys
import tempfile

from unicorn import UC_HOOK_CODE
from unicorn import arm64_const as arm

SCRIPTS = Path(__file__).resolve().parent
REG = (arm.UC_ARM64_REG_X0, arm.UC_ARM64_REG_X1, arm.UC_ARM64_REG_X2, arm.UC_ARM64_REG_X3)
PRIVATE = ((1, 2), (1, 3), (2, 2), (2, 3), (3, 0), (3, 1))
PUBLIC = ((1, 0), (1, 1), (2, 0), (2, 1))
DATA = 0x4000000
TASK, OTHER, CHILD, ROOT, KCHILD = (DATA + n * 0x2000 for n in range(5))
THREAD, TRO, ENTROPY = DATA + 0xa000, DATA + 0xb000, DATA + 0xc000
OPERANDS = (0x2468, 0x34568, 0x12908, 0x719a)


def build_fixture(tree, work):
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from kc_image import Image
    objects = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT'
    fixture = work / 'fixture.o'
    record = json.loads((objects / 'start.o.json').read_text().strip().rstrip(','))
    clang = record['arguments'][0]
    subprocess.run([clang, '-target', 'arm64e-apple-ios18.0', '-x', 'assembler-with-cpp', '-mkernel', '-c',
                    SCRIPTS / 'fixtures/ios18-private-pac.s', '-o', fixture], check=True)
    assert struct.unpack_from('<I', fixture.read_bytes(), 8)[0] == 0xc0000002
    binary = work / 'private-keys'
    ld = Path(os.environ.get('UNIXNU_TOOLCHAIN', '/opt/unixnu-linux')) / 'CommandLineTools/usr/bin/ld'
    subprocess.run([ld, '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0', '-kext',
                    '-undefined', 'dynamic_lookup', '-o', binary,
                    *(objects / f'{name}.o' for name in ('start', 'locore', 'arm_init', 'machine_routines')),
                    fixture], check=True)
    dis = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--no-show-raw-insn', binary], text=True)
    asm = (objects / 'assym.s').read_text()
    offsets = {name: int(re.search(r'^#define ' + name + r' (\d+)$', asm, re.M)[1])
               for name in ('TH_THREAD_RO', 'THREAD_RO_TASK', 'TASK_NATIVE_PRIVATE_KEYS', 'SS64_X0', 'SS64_SP')}
    return Image(binary.read_bytes()), dis, offsets


def read_keys(cpu, regs):
    return tuple(cpu.cpr_read(3, 0, 2, crm, op2) for crm, op2 in regs)


def words(values):
    return struct.pack('<' + 'Q' * len(values), *values)


def run(tree):
    common = runpy.run_path(str(SCRIPTS / 'test-ios18-kc-rebase.py'))
    locate = common['instruction']
    with tempfile.TemporaryDirectory() as directory:
        image, dis, offsets = build_fixture(tree, Path(directory))
    syms = {name: a for a, names in image.symbols().items() for name in names}
    bank = syms['_arm64_native_pac_private']
    stack = common['STACK'] + 0x8000
    stop = common['STACK'] + 4096
    rng, = locate(dis, r'mrs\s+x1, (?:S3_3_C2_C4_0|RNDR)')
    reset_code = dis[:dis.index(f'{rng:x}:')]
    feature = int(re.findall(r'^\s*([0-9a-f]+):\s+mrs\s+x1, ID_AA64ISAR0_EL1$', reset_code, re.M)[-1], 16)
    halt = int(re.findall(r'^\s*([0-9a-f]+):\s+b\s+0x\1$', reset_code, re.M)[-1], 16)
    # The boot bank address is loaded before the warm-reset branch immediately ahead of ISAR0.
    begin = int(re.findall(r'^\s*([0-9a-f]+):\s+adrp\s+x0, .*$', reset_code, re.M)[-1], 16)
    reads = [int(pc, 16) for pc in re.findall(r'^\s*([0-9a-f]+):\s+mrs\s+x1, AP(?:IB|DB|GA)Key(?:Lo|Hi)_EL1$', dis, re.M)]
    assert len(reads) == 6
    last_check = dis[dis.index(f'{reads[-1]:x}:'):]
    boot_end = int(re.search(r'^\s*([0-9a-f]+):\s+b.ne\s+' + hex(halt) + '$', last_check, re.M)[1], 16) + 4
    returning, = locate(dis, r'msr\s+APIBKeyLo_EL1, x2')
    ret_prefix = dis[:dis.index(f'{returning:x}:')]
    ret_begin = int(re.findall(r'^\s*([0-9a-f]+):\s+mrs\s+x1, SPSR_EL1$', ret_prefix, re.M)[-1], 16)
    ret_end = int(re.search(r'^\s*[0-9a-f]+:\s+tbnz\s+w1, #0x2, 0x([0-9a-f]+)$',
                            dis[dis.index(f'{ret_begin:x}:'):], re.M)[1], 16)
    eret = int(re.search(r'^\s*([0-9a-f]+):\s+eret$', dis[dis.index(f'{ret_end:x}:'):], re.M)[1], 16)
    vectors = []
    for index, kind in enumerate(('synchronous', 'irq', 'fiq', 'serror')):
        name = f'el0_{kind}_vector_64_long'
        end, = locate(common['function'](dis, name).split('TPIDR_EL1', 1)[0], r'msr\s+APGAKeyHi_EL1, x1')
        vectors.append((syms['_ExceptionVectorsBase'] + 0x400 + index * 0x80, end + 12))

    def machine():
        cpu = common['new_cpu'](image)
        cpu.cpr_write(3, 0, 1, 0, 2, 3 << 20)  # CPACR_EL1.FPEN for task copies
        cpu.mem_map(DATA, 0x10000)
        cpu.mem_write(syms['_kernel_task'], words((ROOT,)))
        return cpu

    def execute(cpu, first, last):
        # Unicorn implements its end address as WFI, which can trap at EL0.
        hook = cpu.hook_add(UC_HOOK_CODE, lambda uc, *_: uc.emu_stop(), begin=last, end=last)
        try:
            cpu.emu_start(first, 0, count=4096)
        finally:
            cpu.hook_del(hook)
        assert cpu.reg_read(arm.UC_ARM64_REG_PC) == last, (hex(first), hex(last))

    def reset(cpu, draws, *, warm=False, has_rng=True, success=True, bad_read=None):
        pending = iter(draws)
        def read(cpu, pc, size, _):
            if pc == feature:
                cpu.reg_write(REG[1], int(has_rng) << 60)
            elif pc == rng:
                value = next(pending)
                cpu.reg_write(REG[1], 0 if value is None else value)
                cpu.reg_write(arm.UC_ARM64_REG_NZCV, 1 << 30 if value is None else 0)
            else:
                cpu.reg_write(REG[1], read_keys(cpu, PRIVATE)[bad_read] ^ 1)
            cpu.reg_write(arm.UC_ARM64_REG_PC, pc + size)
        inputs = [feature, rng]
        if bad_read is not None:
            inputs.append(reads[bad_read])
        hooks = [cpu.hook_add(UC_HOOK_CODE, read, begin=p, end=p) for p in inputs]
        cpu.reg_write(arm.UC_ARM64_REG_X21, int(warm))
        execute(cpu, begin, boot_end if success else halt)
        for hook in hooks:
            cpu.hook_del(hook)
        assert next(pending, 'end') == 'end'

    def invoke(cpu, name, *args):
        for reg, arg in zip(REG, args):
            cpu.reg_write(reg, arg)
        cpu.reg_write(arm.UC_ARM64_REG_LR, stop)
        execute(cpu, syms[name], stop)
        return tuple(cpu.reg_read(r) for r in REG[:3])

    def exception_return(cpu, mode):
        # Enter the return tail with an already authenticated saved state. Run
        # the real register restore and ERET and inspect the resulting privilege.
        pcb = DATA + 0xd000
        cpu.mem_write(pcb + offsets['SS64_X0'], words(OPERANDS))
        cpu.mem_write(pcb + offsets['SS64_SP'], words((stack - 0x1000,)))
        cpu.reg_write(arm.UC_ARM64_REG_PSTATE, 0x3c4)  # EL1t, interrupts masked
        cpu.cpr_write(3, 0, 4, 0, 0, mode)
        cpu.cpr_write(3, 0, 4, 0, 1, syms['_fixture_sign'])
        cpu.reg_write(REG[0], pcb)
        execute(cpu, ret_begin, eret)
        state = cpu.context_save()
        execute(cpu, eret, syms['_fixture_sign'])
        assert cpu.reg_read(arm.UC_ARM64_REG_PSTATE) & 15 == mode
        assert tuple(cpu.reg_read(r) for r in REG) == OPERANDS
        assert cpu.reg_read(arm.UC_ARM64_REG_SP) == stack - 0x1000
        return state

    # Cold starts receive independent entropy. Warm starts use the whole published
    # bank even when their RNG is unavailable. No failed attempt updates a register.
    for warm, has_rng, draws in ((True, False, []), (False, False, []),
                                 (False, True, [None] * 64), (False, True, [37, 49] + [None] * 64)):
        cpu = machine()
        previous = read_keys(cpu, PRIVATE)
        reset(cpu, draws, warm=warm, has_rng=has_rng, success=False)
        assert read_keys(cpu, PRIVATE) == previous and bytes(cpu.mem_read(bank, 56)) == bytes(56)
    print('PASS: unpublished boot bank, missing RNG and two exhausted RNG cases halted before key installation')

    kernel_keys = tuple(secrets.randbits(64) for _ in range(6))
    cpu = machine()
    public = read_keys(cpu, PUBLIC)
    reset(cpu, [x for key in kernel_keys for x in (None, key)])
    assert read_keys(cpu, PRIVATE) == kernel_keys and read_keys(cpu, PUBLIC) == public
    published = bytes(cpu.mem_read(bank, 56))
    assert published == words((*kernel_keys, 1))
    for half in range(6):
        peer = machine()
        peer.mem_write(bank, published)
        reset(peer, [], warm=True, success=False, bad_read=half)
        assert peer.reg_read(REG[1]) == peer.reg_read(REG[2]) == 0
    print('PASS: six register readback mismatches halted before signed kernel execution with cleared scratch registers')
    second = machine()
    different = tuple(secrets.randbits(64) for _ in range(6))
    reset(second, different)
    assert read_keys(second, PRIVATE) == different and different != kernel_keys

    count = 32
    random_words = [secrets.randbits(64) for _ in range(count)]
    cpu.mem_write(ENTROPY, words(random_words))
    cpu.mem_write(syms['_fixture_rng'], words((ENTROPY,)))
    task_keys = {}
    for task, parent, inherit in ((TASK, ROOT, 0), (OTHER, TASK, 0), (CHILD, TASK, 1), (KCHILD, ROOT, 1)):
        invoke(cpu, '_ml_task_set_rop_pid', task, parent, inherit)
        task_keys[task] = struct.unpack('<6Q', cpu.mem_read(task + offsets['TASK_NATIVE_PRIVATE_KEYS'], 48))
    assert task_keys[TASK] == tuple(random_words[1:7]) == task_keys[CHILD]
    assert task_keys[OTHER] == tuple(random_words[8:14])
    assert task_keys[KCHILD] == tuple(random_words[14:20])
    assert len({kernel_keys, *task_keys.values()}) == 4
    task_memory = bytes(cpu.mem_read(DATA, 0x10000))
    kernel_signatures = invoke(cpu, '_fixture_sign', *OPERANDS)
    parent_signatures = None
    for core in range(8):
        if core:
            cpu = machine()
            cpu.mem_write(bank, published)
            reset(cpu, [], warm=True, has_rng=False)
            cpu.mem_write(DATA, task_memory)
        assert read_keys(cpu, PRIVATE) == kernel_keys
        assert invoke(cpu, '_fixture_sign', *OPERANDS) == kernel_signatures
        public = read_keys(cpu, PUBLIC)
        cpu.cpr_write(3, 0, 13, 0, 4, THREAD)
        cpu.mem_write(THREAD + offsets['TH_THREAD_RO'], words((TRO,)))
        for task, (entry, entry_end) in zip((TASK, OTHER, CHILD, KCHILD), vectors):
            # An EL1 nested return leaves the bank intact, even with no user task.
            cpu.mem_write(TRO + offsets['THREAD_RO_TASK'], words((0,)))
            exception_return(cpu, 4)
            assert read_keys(cpu, PRIVATE) == kernel_keys
            cpu.mem_write(TRO + offsets['THREAD_RO_TASK'], words((task,)))
            exception_state = exception_return(cpu, 0)
            assert read_keys(cpu, PRIVATE) == task_keys[task]
            signed = invoke(cpu, '_fixture_sign', *OPERANDS)
            plain = invoke(cpu, '_fixture_auth', *signed, OPERANDS[3])
            assert plain[:2] == OPERANDS[:2]
            assert signed != kernel_signatures
            if task == TASK and parent_signatures is None:
                parent_signatures = signed
            assert (signed == parent_signatures) == (task == TASK or task == CHILD)
            # Supply architectural exception entry state, then execute the XNU vector.
            # The saved EL1 context already contains the outgoing task's keys.
            cpu.context_restore(exception_state)
            assert read_keys(cpu, PRIVATE) == task_keys[task]
            cpu.reg_write(arm.UC_ARM64_REG_PSTATE, 0x3c5)  # EL1h, interrupts masked
            cpu.reg_write(REG[0], OPERANDS[0])
            cpu.reg_write(REG[1], OPERANDS[1])
            cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
            execute(cpu, entry, entry_end)
            assert cpu.mem_read(stack - 16, 16) == words(OPERANDS[:2])
            cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
            assert read_keys(cpu, PRIVATE) == kernel_keys and read_keys(cpu, PUBLIC) == public
            assert invoke(cpu, '_fixture_sign', *OPERANDS) == kernel_signatures
    print('PASS: two cold boots, seven secondary starts, 32 EL0 returns through four vector types, 32 nested EL1 returns')
    print('PASS: IB/DB pointer authentication and GA codes agree across CPUs and fork, with distinct kernel and new-task keys')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    run(parser.parse_args().tree.resolve())
