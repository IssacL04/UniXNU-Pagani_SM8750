#!/usr/bin/env python3
"""Execute the PKX110 arm_init.o boot-collection fixups on the complete 22H384 kernelcache."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import struct
import subprocess
import sys
import tempfile
import tomllib

from unicorn import Uc, UcError, UC_ARCH_ARM64, UC_ERR_EXCEPTION, UC_MODE_ARM, UC_PROT_READ, UC_PROT_WRITE, UC_TLB_VIRTUAL
from unicorn import arm64_const as arm

from fixtures.ios18_pac_reset import ADDRESS, PRIVATE, NativePacReset, read_keys

DEVICE = Path(__file__).resolve().parents[1]
STACK, TABLE = 0x2000000, 0x2100000
PAGE = 4096


def linked_code(tree, work, image_class):
    native = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/arm_init.o'
    verifier = work / 'verify.o'
    sys.path.insert(0, str(tree / 'scripts'))
    compile_command = runpy.run_path(str(tree / 'scripts/build-arm-platform.py'))['compile_command']
    record = json.loads(native.with_suffix('.o.json').read_text().strip().rstrip(','))
    subprocess.run([*compile_command(record, DEVICE / 'scripts/fixtures/ios18-kc-pointers.c', verifier),
                    '-Wno-missing-include-dirs', '-Wno-unsafe-buffer-usage'], cwd=record['directory'], check=True)
    linker = Path(os.environ.get('UNIXNU_TOOLCHAIN', '/opt/unixnu-linux')) / 'CommandLineTools/usr/bin/ld'
    bundle = work / 'boot-test'
    objects = native.parents[2]
    subprocess.run([linker, '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0', '-kext',
                    '-undefined', 'dynamic_lookup', '-o', bundle, native, native.with_name('start.o'),
                    native.with_name('arm_vm_init.o'),
                    objects / 'pexpert/DEVELOPMENT/kcformat.o', objects / 'libkern/DEVELOPMENT/OSRuntime.cpo',
                    objects / 'libkern/DEVELOPMENT/kernel_mach_header.o', verifier], check=True)
    dis = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--no-show-raw-insn', bundle], text=True)
    return image_class(bundle.read_bytes()), dis


def instruction(text, pattern):
    found, = re.finditer(r'^\s*([a-f0-9]+):\s+' + pattern + '$', text, re.M)
    return (int(found[1], 16), *found.groups()[1:])


def function(dis, name):
    return dis.split('\n' + name + ':\n', 1)[1].split('\n_', 1)[0]


def new_cpu(code):
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM64_MAX)
    cpu.ctl_set_tlb_mode(UC_TLB_VIRTUAL)  # use the collection's linked kernel VAs
    for s in code.segments:
        if s['size']:
            cpu.mem_map(s['va'], (s['size'] + PAGE - 1) & -PAGE)
            cpu.mem_write(s['va'], code.data[s['fileoff']:s['fileoff'] + s['filesize']])
    cpu.mem_map(STACK, 0x10000)
    cpu.reg_write(arm.UC_ARM64_REG_SP, STACK + 0x8000)
    cpu.cpr_write(3, 6, 1, 1, 0, (3 << 16) | (1 << 10) | 1)
    cpu.cpr_write(3, 4, 1, 1, 0, (3 << 40) | (1 << 31))
    cpu.cpr_write(3, 0, 2, 0, 2, 25 | (25 << 16) | (2 << 30))
    cpu.cpr_write(3, 0, 1, 0, 0, (1 << 31) | (1 << 30) | (1 << 27) | (1 << 13))
    return cpu


def verify_headers(cpu, cache, slide):
    from kc_image import Image, LC_FILESET_ENTRY, LC_SEGMENT_64
    structors = set()
    for va, fileoff in [(cache.base, 0), *cache.entries.values()]:
        header = Image(cache.data, fileoff)
        header_size = 32 + struct.unpack_from('<I', cache.data, fileoff + 20)[0]
        memory = cpu.mem_read(va + slide, header_size)
        for command, at, _ in header.commands:
            off = at - fileoff
            if command == LC_FILESET_ENTRY:
                assert struct.unpack_from('<Q', memory, off + 8)[0] == struct.unpack_from('<Q', cache.data, at + 8)[0] + slide
            if command != LC_SEGMENT_64:
                continue
            assert struct.unpack_from('<Q', memory, off + 24)[0] == struct.unpack_from('<Q', cache.data, at + 24)[0] + slide
            count, = struct.unpack_from('<I', cache.data, at + 64)
            for i in range(count):
                section = at + 72 + i * 80
                addr, size = struct.unpack_from('<QQ', cache.data, section + 32)
                actual, = struct.unpack_from('<Q', memory, section - fileoff + 32)
                assert actual == addr + slide
                if cache.data[section + 64] in (9, 10):  # S_MOD_INIT_FUNC_POINTERS, S_MOD_TERM_FUNC_POINTERS
                    structors.update(range(addr, addr + size, 8))
    return structors


def verify_pointers(cpu, verifier, base, sites, records):
    cpu.mem_write(TABLE, records)
    cpu.mem_write(STACK, bytes(16))
    for register, value in zip((arm.UC_ARM64_REG_X0, arm.UC_ARM64_REG_X1,
                                arm.UC_ARM64_REG_X2, arm.UC_ARM64_REG_X3), (base, TABLE, len(sites), STACK)):
        cpu.reg_write(register, value)
    cpu.reg_write(arm.UC_ARM64_REG_LR, STACK + PAGE)
    cpu.emu_start(verifier, STACK + PAGE, count=100_000_000)
    assert cpu.reg_read(arm.UC_ARM64_REG_PC) == STACK + PAGE, 'verifier did not return'
    error = cpu.reg_read(arm.UC_ARM64_REG_W0)
    assert not error, f'pointer mismatch at {list(sites)[error - 1]:#x}'
    return struct.unpack('<4I', cpu.mem_read(STACK, 16))


def verify_collection(code, dis, cache, slide):
    cpu = new_cpu(code)
    boot_words = tuple(secrets.randbits(64) for _ in range(14))
    NativePacReset(dis).run(cpu, boot_words)
    assert read_keys(cpu, PRIVATE + ADDRESS) == boot_words[:10]
    base = cache.base + slide
    expected = cache.fixups()
    packed = b''.join(struct.pack('<IIHBB', site - cache.base, target - cache.base, diversity or 0,
                                  address_diverse or 0, key if auth else 0xff)
                      for site, (target, auth, key, diversity, address_diverse) in expected.items())
    cpu.mem_map(TABLE, (len(packed) + PAGE - 1) & -PAGE)
    for s in cache.segments:
        if not s['size']:
            continue
        access = UC_PROT_READ
        if s['name'] in ('__DATA_CONST', '__DATA'):
            access |= UC_PROT_WRITE
        cpu.mem_map(s['va'] + slide, s['size'], access)
        cpu.mem_write(s['va'] + slide, cache.data[s['fileoff']:s['fileoff'] + s['filesize']])

    # Enter after arm_set_kernel_tbi and the linker load of the native kernel header.
    # arm_init must find the outer collection from the genuine kernel member itself.
    primary = function(dis, '_arm_init')
    pc, reg = instruction(primary, r'ldr\s+(x\d+), .* ; literal pool symbol address: __mh_execute_header')
    register, = instruction(primary, r'bl\s+_PE_set_kc_header')
    cpu.reg_write(getattr(arm, 'UC_ARM64_REG_' + reg.upper()), cache.entries['com.apple.kernel'][0] + slide)
    cpu.emu_start(pc + 4, register, count=100_000_000)
    assert cpu.reg_read(arm.UC_ARM64_REG_PC) == register
    assert [cpu.reg_read(r) for r in (arm.UC_ARM64_REG_X0, arm.UC_ARM64_REG_X1, arm.UC_ARM64_REG_X2)] == [1, base, slide]
    boot_state = cpu.context_save()

    symbols = {name: pc for pc, names in code.symbols().items() for name in names}
    signed = verify_pointers(cpu, symbols['_verify_kc_pointers'], base, expected, packed)
    kinds = Counter(key if auth else 'plain' for _, auth, key, _, _ in expected.values())
    assert kinds == {'plain': 59125, 0: 359255, 2: 2202}, kinds
    assert all(bool(signed[key]) == bool(kinds[key]) for key in range(4))

    # Restore just the known fixup slots in a host copy. Every other byte, including
    # headers, padding and code, must still match the collection passed to arm_init.
    for s in cache.segments:
        if s['filesize']:
            before = cache.data[s['fileoff']:s['fileoff'] + s['filesize']]
            after = cpu.mem_read(s['va'] + slide, len(before))
            for site in expected:
                at = site - s['va']
                if 0 <= at < len(before):
                    after[at:at + 8] = before[at:at + 8]
            assert after == before, s['name']
    print(f"PASS: collection at {base:#x}, {len(expected)} fixups: {kinds['plain']} plain, "
          f"{kinds[0]} IA, {kinds[2]} DA; all other bytes match after native cold-reset key installation")

    # Allow header and symbol updates in the bootstrap mappings. The donor's
    # executable segment stays read-only. Resume the same arm_init invocation.
    for s in cache.segments:
        if s['name'] in ('__TEXT', '__PRELINK_TEXT', '__LINKEDIT'):
            cpu.mem_protect(s['va'] + slide, s['size'], UC_PROT_READ | UC_PROT_WRITE)
    cpu.context_restore(boot_state)
    signed_call, = instruction(primary, r'bl\s+_OSRuntimeSignStructorsInFileset')
    copy = re.search(r'^\s*([a-f0-9]+):\s+bl\s+.* ; symbol stub for: _memcpy$',
                     primary[primary.index(f'{signed_call:x}:'):], re.M)
    stop = int(copy[1], 16)
    cpu.emu_start(register, stop, count=100_000_000)
    assert cpu.reg_read(arm.UC_ARM64_REG_PC) == stop
    for name, value in (('_vm_kernel_slide', slide), ('_segLOWESTKC', base),
                        ('_segHIGHESTKC', max(s['va'] + s['size'] for s in cache.segments) + slide),
                        ('_collection_base_pointers', base), ('_collection_mach_headers', base)):
        assert struct.unpack('<Q', cpu.mem_read(symbols[name], 8))[0] == value, name
    structors = sorted(verify_headers(cpu, cache, slide))
    assert len(cache.entries) == 224 and len(structors) == 4016
    table = b''.join(struct.pack('<IIHBB', site - cache.base, expected[site][0] - cache.base, 0, 0, 0xfe)
                     for site in structors)
    verify_pointers(cpu, symbols['_verify_kc_pointers'], base, structors, table)
    print(f'PASS: registered collection, {1 + len(cache.entries)} headers adjusted, '
          f'{len(structors)} initializer and terminator pointers authenticated')


def verify_failure(code, dis):
    # Inject a failed walker status at its compiled branch, without modifying a collection.
    cpu = new_cpu(code)
    for func, success, auxiliary in (('_arm_init', '_PE_set_kc_header', False),
                                     ('_arm_auxkc_init', '_kernel_collection_adjust_mh_addrs', True)):
        body = function(dis, func)
        prefix = body[:re.search(r'\bbl\s+[^\n]*' + success + r'$', body, re.M).start()]
        branch, reg, target = re.findall(r'^\s*([0-9a-f]+):\s+cbnz\s+(w\d+), 0x([0-9a-f]+)$', prefix, re.M)[-1]
        cpu.reg_write(getattr(arm, 'UC_ARM64_REG_' + reg.upper()), 1)
        if auxiliary:
            cold = re.search(r'^\s*' + target + r':\s+bl\s+(_arm_auxkc_init\.cold\.\d+)$', dis, re.M)[1]
            panic, = instruction(function(dis, cold), r'bl\s+.* ; symbol stub for: _panic')
            cpu.emu_start(int(branch, 16), panic, count=40)
            assert cpu.reg_read(arm.UC_ARM64_REG_PC) == panic
            assert b'collection chained fixups failed' in cpu.mem_read(cpu.reg_read(arm.UC_ARM64_REG_X0), 72)
        else:
            try:
                cpu.emu_start(int(branch, 16), STACK, count=4)
            except UcError as exc:
                assert exc.errno == UC_ERR_EXCEPTION and cpu.reg_read(arm.UC_ARM64_REG_PC) == int(target, 16)
                assert re.search(r'^\s*' + target + r':\s+brk\s+#0x1$', dis, re.M)
            else:
                raise AssertionError('primary fixup failure did not halt')
    print('PASS: injected fixup failure halts primary before registration and reaches panic before auxiliary adjustment')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--tree', type=Path, required=True)
    ap.add_argument('--kernelcache', type=Path, required=True)
    args = ap.parse_args()
    tree = args.tree.resolve()
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from kc_image import Image
    from fileset_emit import dependency_closure, rebase_collection
    prelink = tomllib.loads((DEVICE / 'board.toml').read_text())['os_overrides']['ios-18.7.11-22H384']['kernel']['prelink']
    data = args.kernelcache.read_bytes()
    assert hashlib.sha256(data).hexdigest() == prelink['kernelcache_sha256']
    donor = Image(data)
    with tempfile.TemporaryDirectory() as directory:
        code, dis = linked_code(tree, Path(directory), Image)
    verify_failure(code, dis)
    verify_collection(code, dis, donor, 0)
    roots = set(prelink['roots'])
    identifier, addr = prelink['early_security_init'].split('=')
    filtered, _, _ = rebase_collection(donor, donor.base, dependency_closure(donor, roots),
                                       {identifier: int(addr, 0)}, roots)
    verify_collection(code, dis, filtered, 32 << 20)
