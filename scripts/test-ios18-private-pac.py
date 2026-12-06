#!/usr/bin/env python3
"""Exercise PKX110 reset, task creation and exception key switches from the Darwin 24 build."""
import argparse
import hmac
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

from unicorn import arm64_const as arm

from fixtures.ios18_pac_reset import ADDRESS, PRIVATE, NativePacReset, execute, read_keys

SCRIPTS = Path(__file__).resolve().parent
REG = (arm.UC_ARM64_REG_X0, arm.UC_ARM64_REG_X1, arm.UC_ARM64_REG_X2, arm.UC_ARM64_REG_X3)
DATA = 0x4000000
TASK, OTHER, CHILD, ROOT, KCHILD = (DATA + n * 0x2000 for n in range(5))
THREAD, TRO, ENTROPY = DATA + 0xa000, DATA + 0xb000, DATA + 0xc000
OPERANDS = (0x2468, 0x34568, 0x12908, 0x719a)


def build_fixture(tree, work, page_fixture=None):
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from kc_image import Image
    objects = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT'
    fixture = work / 'fixture.o'
    record = json.loads((objects / 'start.o.json').read_text().strip().rstrip(','))
    clang = record['arguments'][0]
    subprocess.run([clang, '-target', 'arm64e-apple-ios18.0', '-x', 'assembler-with-cpp', '-mkernel', '-c',
                    SCRIPTS / 'fixtures/ios18-private-pac.s', '-o', fixture], check=True)
    assert struct.unpack_from('<I', fixture.read_bytes(), 8)[0] == 0xc0000002
    sys.path.insert(0, str(tree / 'scripts'))
    compile_command = runpy.run_path(str(tree / 'scripts/build-arm-platform.py'))['compile_command']
    digest = work / 'digest.o'
    record = json.loads((objects / 'ccsha256_ltc_di.o.json').read_text().strip().rstrip(','))
    subprocess.run([*compile_command(record, SCRIPTS / 'fixtures/ios18-pac-digest.c', digest),
                    '-Wno-missing-include-dirs', '-Wno-unsafe-buffer-usage'], cwd=record['directory'], check=True)
    page_objects = page_fixture(tree, work) if page_fixture else []
    binary = work / 'private-keys'
    ld = Path(os.environ.get('UNIXNU_TOOLCHAIN', '/opt/unixnu-linux')) / 'CommandLineTools/usr/bin/ld'
    subprocess.run([ld, '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0', '-kext',
                    '-undefined', 'dynamic_lookup', '-o', binary,
                    *(objects / f'{name}.o' for name in (
                        'start', 'locore', 'arm_init', 'machine_routines', 'machine_routines_apple', 'pmap', 'vm_shared_region_pager',
                        'cchkdf', 'cchmac', 'cchmac_init', 'cchmac_update', 'cchmac_final', 'ccdigest_init',
                        'ccdigest_update', 'ccdigest_final_64be', 'ccsha256_ltc_di', 'ccsha256_initial_state',
                        'ccsha256_ltc_compress', 'ccsha256_K', 'cc_clear', 'cc_dit', 'memset_s', 'bcopy', 'bzero')),
                    objects.parents[1] / 'libkern/DEVELOPMENT/stack_protector.o', digest, fixture, *page_objects], check=True)
    dis = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--no-show-raw-insn', binary], text=True)
    asm = (objects / 'assym.s').read_text()
    offsets = {name: int(re.search(r'^#define ' + name + r' (\d+)$', asm, re.M)[1])
               for name in ('TH_THREAD_RO', 'THREAD_RO_TASK', 'TASK_NATIVE_PRIVATE_KEYS', 'TASK_JOP_PID', 'TH_NATIVE_REGION_KEYS',
                            'TH_JOP_PID', 'TH_ARM_MACHINE_FLAGS', 'ACT_CPUDATAP', 'NATIVE_PAC_BOOT_READY', 'SS64_X0', 'SS64_SP')}
    return Image(binary.read_bytes()), dis, offsets


def words(values):
    return struct.pack('<' + 'Q' * len(values), *values)


def region_keys(secret, identifier):
    info = struct.pack('<16sQ', b'XNU user PAC v1', identifier)
    return hmac.digest(words(secret), info + bytes((1,)), 'sha256')


def run(tree, *, page_fixture=None, page_check=None):
    common = runpy.run_path(str(SCRIPTS / 'test-ios18-kc-rebase.py'))
    locate = common['instruction']
    with tempfile.TemporaryDirectory() as directory:
        image, dis, offsets = build_fixture(tree, Path(directory), page_fixture)
    syms = {name: a for a, names in image.symbols().items() for name in names}
    bank = syms['_arm64_native_pac_boot']
    stack = common['STACK'] + 0x8000
    stop = common['STACK'] + 4096
    reset = NativePacReset(dis).run
    returning, = locate(dis, r'msr\s+APIBKeyLo_EL1, x2')
    ret_prefix = dis[:dis.index(f'{returning:x}:')]
    ret_begin = int(re.findall(r'^\s*([0-9a-f]+):\s+mrs\s+x1, SPSR_EL1$', ret_prefix, re.M)[-1], 16)
    ret_end = int(re.search(r'^\s*[0-9a-f]+:\s+tbnz\s+w1, #0x2, 0x([0-9a-f]+)$',
                            dis[dis.index(f'{ret_begin:x}:'):], re.M)[1], 16)
    eret = int(re.search(r'^\s*([0-9a-f]+):\s+eret$', dis[dis.index(f'{ret_end:x}:'):], re.M)[1], 16)
    vectors = []
    for index, kind in enumerate(('synchronous', 'irq', 'fiq', 'serror')):
        name = f'el0_{kind}_vector_64_long'
        end, = locate(common['function'](dis, name).split('TPIDR_EL1', 1)[0], r'msr\s+APDAKeyHi_EL1, x1')
        vectors.append((syms['_ExceptionVectorsBase'] + 0x400 + index * 0x80, end + 12))

    def machine():
        cpu = common['new_cpu'](image)
        cpu.cpr_write(3, 0, 1, 0, 2, 3 << 20)  # CPACR_EL1.FPEN for task copies
        cpu.mem_map(DATA, 0x14000)
        cpu.mem_write(syms['_kernel_task'], words((ROOT,)))
        return cpu

    def invoke(cpu, name, *args):
        for i, arg in enumerate(args):
            cpu.reg_write(getattr(arm, f'UC_ARM64_REG_X{i}'), arg)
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
    bank_bytes = offsets['NATIVE_PAC_BOOT_READY'] + 8
    for warm, has_rng, draws in ((True, False, []), (False, False, []),
                                 (False, True, [None] * 64), (False, True, [37, 49] + [None] * 64)):
        cpu = machine()
        previous = read_keys(cpu, PRIVATE + ADDRESS)
        reset(cpu, draws, warm=warm, has_rng=has_rng, success=False)
        assert read_keys(cpu, PRIVATE + ADDRESS) == previous and bytes(cpu.mem_read(bank, bank_bytes)) == bytes(bank_bytes)
    print('PASS: unpublished boot bank, missing RNG and two exhausted RNG cases halted before key installation')

    kernel_keys = tuple(secrets.randbits(64) for _ in range(6))
    cpu = machine()
    address_keys = tuple(secrets.randbits(64) for _ in range(4))
    secret = tuple(secrets.randbits(64) for _ in range(4))
    boot_words = (*kernel_keys, *address_keys, *secret)
    reset(cpu, [x for key in boot_words for x in (None, key)])
    assert read_keys(cpu, PRIVATE) == kernel_keys and read_keys(cpu, ADDRESS) == address_keys
    published = bytes(cpu.mem_read(bank, bank_bytes))
    assert published == words((*boot_words, 1))
    for half in range(10):
        peer = machine()
        peer.mem_write(bank, published)
        reset(peer, [], warm=True, success=False, bad_read=half)
        assert peer.reg_read(REG[1]) == peer.reg_read(REG[2]) == 0
    print('PASS: ten register readback mismatches halted before signed kernel execution with cleared scratch registers')
    second = machine()
    different = tuple(secrets.randbits(64) for _ in range(len(boot_words)))
    reset(second, different)
    assert read_keys(second, PRIVATE + ADDRESS) == different[:10] and different != boot_words

    cpu.mem_write(ENTROPY, words((0, 1, 0, 0x175)))
    cpu.mem_write(syms['_fixture_rng'], words((ENTROPY,)))
    assert invoke(cpu, '_generate_jop_key')[0] == 0x175
    assert cpu.mem_read(syms['_fixture_rng'], 8) == words((ENTROPY + 32,))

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
    signatures_by_region = {}
    for core in range(8):
        if core:
            cpu = machine()
            cpu.mem_write(bank, published)
            reset(cpu, [], warm=True, has_rng=False)
            cpu.mem_write(DATA, task_memory)
        assert read_keys(cpu, PRIVATE) == kernel_keys
        assert invoke(cpu, '_fixture_sign', *OPERANDS) == kernel_signatures
        invoke(cpu, '_fixture_bind_digest', syms['_ccsha256_ltc_di'])
        default, _, _ = invoke(cpu, '_ml_default_jop_pid')
        assert default == 1
        region_ids = {TASK: default, CHILD: default, OTHER: 0x175, KCHILD: 0x390}
        cpu.mem_write(THREAD + offsets['ACT_CPUDATAP'], words((DATA + 0xe000,)))
        cpu.cpr_write(3, 0, 13, 0, 4, THREAD)
        cpu.mem_write(THREAD + offsets['TH_THREAD_RO'], words((TRO,)))
        for task, (entry, entry_end) in zip((TASK, OTHER, CHILD, KCHILD), vectors):
            # An EL1 nested return leaves the bank intact, even with no user task.
            cpu.mem_write(TRO + offsets['THREAD_RO_TASK'], words((0,)))
            exception_return(cpu, 4)
            assert read_keys(cpu, PRIVATE) == kernel_keys
            cpu.mem_write(TRO + offsets['THREAD_RO_TASK'], words((task,)))
            region = region_ids[task]
            cpu.mem_write(task + offsets['TASK_JOP_PID'], words((region,)))
            invoke(cpu, '_ml_thread_set_jop_pid', THREAD, task)
            assert cpu.mem_read(THREAD + offsets['TH_JOP_PID'], 8) == words((region,))
            assert cpu.mem_read(THREAD + offsets['TH_NATIVE_REGION_KEYS'], 32) == region_keys(secret, region)
            # The pager thread can belong to a different shared region.
            target = region_ids[OTHER] if region == default else default
            cpu.reg_write(arm.UC_ARM64_REG_PSTATE, cpu.reg_read(arm.UC_ARM64_REG_PSTATE) | 0x200 | (core << 6))
            kernel_daif = cpu.reg_read(arm.UC_ARM64_REG_PSTATE) & 0x3c0
            pager = tuple(invoke(cpu, '_pmap_sign_user_ptr', ptr, key, OPERANDS[3], target)[0]
                          for ptr, key in zip(OPERANDS[:2], (0, 2)))
            signatures_by_region.setdefault(target, set()).add(pager)
            for signed_ptr, ptr, key in zip(pager, OPERANDS, (0, 2)):
                # Directly alter a PAC bit on a synthetic test pointer.
                bad = signed_ptr ^ (1 << 48)
                rejected = invoke(cpu, '_pmap_auth_user_ptr', bad, key, OPERANDS[3], target)[0]
                assert rejected == (ptr | (1 << (53 if key == 2 else 61)))
                assert invoke(cpu, '_pmap_auth_user_ptr', signed_ptr, key, OPERANDS[3], target)[0] == ptr
                assert read_keys(cpu, ADDRESS) == address_keys
            assert cpu.reg_read(arm.UC_ARM64_REG_PSTATE) & 0x3c0 == kernel_daif
            exception_state = exception_return(cpu, 0)
            assert words(read_keys(cpu, ADDRESS)) == region_keys(secret, region)
            signed_a = invoke(cpu, '_fixture_sign_region', *OPERANDS)[:2]
            assert invoke(cpu, '_fixture_auth_region', *signed_a, 0, OPERANDS[3])[:2] == OPERANDS[:2]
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
            assert read_keys(cpu, PRIVATE) == kernel_keys and read_keys(cpu, ADDRESS) == address_keys
            assert invoke(cpu, '_fixture_sign', *OPERANDS) == kernel_signatures
            home = tuple(invoke(cpu, '_pmap_sign_user_ptr', ptr, key, OPERANDS[3], region)[0]
                         for ptr, key in zip(OPERANDS[:2], (0, 2)))
            assert signed_a == home
            signatures_by_region.setdefault(region, set()).add(signed_a)
    assert len(signatures_by_region) == 3 and all(len(v) == 1 for v in signatures_by_region.values())
    print('PASS: EL0 and the native pmap agree on IA/DA for shared and distinct regions on eight CPUs')
    print('PASS: two cold boots, seven secondary starts, 32 EL0 returns through four vector types, 32 nested EL1 returns')
    print('PASS: IB/DB pointer authentication and GA codes agree across CPUs and fork, with distinct kernel and new-task keys')

    # Mixed arm64/arm64e EL0 policy: disabling user JOP clears SCTLR_EL1.{EnIA,EnDA}
    # on EL0 return, and every EL0->EL1 vector re-enables them before kernel code runs.
    pac_ia_da = (1 << 31) | (1 << 27)
    cpu.mem_write(TRO + offsets['THREAD_RO_TASK'], words((TASK,)))
    invoke(cpu, '_ml_thread_set_jop_pid', THREAD, TASK)
    cpu.cpr_write(3, 0, 13, 0, 4, THREAD)
    for entry, entry_end in vectors:
        cpu.mem_write(THREAD + offsets['TH_ARM_MACHINE_FLAGS'], struct.pack('<I', 1 << 1))  # DISABLE_USER_JOP
        saved = exception_return(cpu, 0)
        assert (cpu.cpr_read(3, 0, 1, 0, 0) & pac_ia_da) == 0
        cpu.context_restore(saved)
        cpu.reg_write(arm.UC_ARM64_REG_PSTATE, 0x3c5)
        cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
        execute(cpu, entry, entry_end)
        cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
        assert (cpu.cpr_read(3, 0, 1, 0, 0) & pac_ia_da) == pac_ia_da
    cpu.mem_write(THREAD + offsets['TH_ARM_MACHINE_FLAGS'], struct.pack('<I', 0))
    saved = exception_return(cpu, 0)
    assert (cpu.cpr_read(3, 0, 1, 0, 0) & pac_ia_da) == pac_ia_da
    cpu.context_restore(saved)
    cpu.reg_write(arm.UC_ARM64_REG_PSTATE, 0x3c5)
    cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
    execute(cpu, *vectors[0])
    cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
    print('PASS: mixed arm64/arm64e EL0 policy toggles SCTLR_EL1.{EnIA,EnDA} and restores them on all four EL0->EL1 vectors')

    if page_check:
        # The worker and consumer have separate task/thread structures on one CPU.
        consumer, consumer_ro = DATA + 0x10000, DATA + 0x12000
        cpu.mem_write(consumer + offsets['TH_THREAD_RO'], words((consumer_ro,)))
        cpu.mem_write(consumer + offsets['ACT_CPUDATAP'], words((DATA + 0xe000,)))
        cpu.mem_write(consumer_ro + offsets['THREAD_RO_TASK'], words((TASK,)))
        cpu.mem_write(TRO + offsets['THREAD_RO_TASK'], words((OTHER,)))
        invoke(cpu, '_ml_thread_set_jop_pid', consumer, TASK)
        invoke(cpu, '_ml_thread_set_jop_pid', THREAD, OTHER)

        def enter_consumer():
            assert read_keys(cpu, ADDRESS) == address_keys
            cpu.cpr_write(3, 0, 13, 0, 4, consumer)
            return exception_return(cpu, 0)

        def return_to_pager(outgoing_state):
            # Supply the architectural EL1 exception-entry context as above.
            cpu.context_restore(outgoing_state)
            cpu.reg_write(arm.UC_ARM64_REG_PSTATE, 0x3c5)
            cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
            execute(cpu, *vectors[0])
            cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
            assert read_keys(cpu, ADDRESS) == address_keys
            cpu.cpr_write(3, 0, 13, 0, 4, THREAD)

        def call(name, *args):
            return invoke(cpu, name, *args)[0]

        page_check(tree, cpu, call, enter_consumer, return_to_pager, default)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    run(parser.parse_args().tree.resolve())
