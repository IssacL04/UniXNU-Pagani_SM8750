"""Exercise the Darwin 24 static trust-cache mapping after the PKX110 bootstrap."""
import os
from pathlib import Path
import re
import struct
import subprocess

from unicorn import Uc, UC_ARCH_ARM64, UC_HOOK_CODE, UC_MODE_ARM, UC_TLB_CPU
from unicorn import arm64_const as arm


PAGE = 4096
BLOCK = 2 << 20


def link_vm(tree, work):
    from kc_image import Image
    objects = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837'
    linker = Path(os.environ.get('UNIXNU_TOOLCHAIN', '/opt/unixnu-linux')) / 'CommandLineTools/usr/bin/ld'
    kernel = objects / 'osfmk/DEVELOPMENT'
    binary = work / 'trust-vm'
    subprocess.run([linker, '-kext', '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0',
                    '-undefined', 'dynamic_lookup', '-o', binary,
                    *(kernel / (n + '.o') for n in ('arm_vm_init', 'pmap', 'machine_routines_asm', 'bzero',
                                                    'bcopy', 'data', 'strnlen', 'strncmp', 'subrs')),
                    objects / 'pexpert/DEVELOPMENT/device_tree.o',
                    objects / 'libkern/DEVELOPMENT/stack_protector.o'], check=True)
    asm = subprocess.check_output(['llvm-objdump', '--macho', '-d', '--no-show-raw-insn', binary], text=True)
    # XNU inlines its full TLB flush. Use the instruction sequence from its VM finalizer.
    finalize = asm.split('\n_arm_vm_prot_finalize:\n', 1)[1].split('\n_', 1)[0]
    flush = re.search(r'^\s*([0-9a-f]+):\s+tlbi\s+vmalle1is\n\s*[0-9a-f]+:\s+dsb\s+ish\n'
                      r'\s*[0-9a-f]+:\s+isb$', finalize, re.M)
    assert flush
    return Image(binary.read_bytes()), int(flush[1], 16)


def check_vm(compiled, donor, bundle, tables, pool, pa, va, cache_offset):
    from kc_image import Image
    from unixnu.devicetree import node
    image, flush = compiled
    cpu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    cpu.ctl_set_cpu_model(arm.UC_CPU_ARM64_MAX)
    cpu.ctl_set_tlb_mode(UC_TLB_CPU)
    symbols = {name: addr for addr, names in image.symbols().items() for name in names}
    for s in image.segments:
        if s['size']:
            cpu.mem_map(s['va'], (s['size'] + PAGE - 1) & -PAGE)
            cpu.mem_write(s['va'], image.data[s['fileoff']:s['fileoff'] + s['filesize']])
    stop = max(s['va'] + s['size'] for s in image.segments)
    stop = (stop + PAGE - 1) & -PAGE
    cpu.mem_map(stop, 0x40000)
    stack = stop + 0x10000
    adt = stack + PAGE
    dest = adt + PAGE
    copy_size = 0x10000
    assert dest + copy_size <= stop + 0x40000 <= BLOCK

    def put(address, value):
        cpu.mem_write(address, struct.pack('<Q', value))

    def word(address):
        return struct.unpack('<Q', cpu.mem_read(address, 8))[0]

    # The XNU object bundle, test stack and result buffer use a private low VA
    # slot. The board's identity and high VA slots retain the actual reset tables.
    auxiliary = pool + len(tables)
    cpu.mem_map(pool, len(tables) + PAGE)
    cpu.mem_write(pool, tables)
    assert word(pool) == 0
    put(pool, auxiliary | 3)
    put(auxiliary, 0x601)
    cache_pa = pa + cache_offset
    cache_va = va + cache_offset
    rounded = (len(bundle) + 0x3fff) & ~0x3fff
    cpu.mem_map(cache_pa, rounded)
    cpu.mem_write(cache_pa, bundle)

    # arm_vm_init allocates the new root and L2 tables before arm_vm_prot_init.
    root = pa + (256 << 20)
    arena = root + 2 * PAGE
    cpu.mem_map(root, 0x10000)
    put(root + ((cache_va >> 30) & 511) * 8, (root + PAGE) | 3)
    inner = Image(donor.data, donor.entries['com.apple.kernel'][1])
    text = next(s for s in inner.segments if s['name'] == '__TEXT')
    for name, value in (('_cpu_tte', va + root - pa), ('_avail_start', arena),
                        ('_gPhysBase', pa), ('_gVirtBase', va), ('_real_phys_size', 4 << 30),
                        ('_real_avail_end', pa + (4 << 30)), ('_segTEXTB', text['va']),
                        ('_segSizeTEXT', text['size']), ('_segLOWESTKC', donor.base)):
        put(symbols[name], value)
    cpu.mem_write(symbols['_PAGE_SHIFT_CONST'], struct.pack('<I', 14))
    memory_map = node('memory-map', [('TrustCache', struct.pack('<QQ', cache_pa, len(bundle)))])
    tree = node('device-tree', children=[node('chosen', children=[memory_map])])
    cpu.mem_write(adt, tree)
    cpu.cpr_write(3, 6, 1, 1, 0, (3 << 16) | (1 << 10) | 1)
    cpu.cpr_write(3, 4, 1, 1, 0, (3 << 40) | (1 << 31))
    cpu.cpr_write(3, 0, 1, 0, 2, 3 << 20)
    cpu.cpr_write(3, 0, 2, 0, 0, pool)
    cpu.cpr_write(3, 0, 2, 0, 1, pool + PAGE)
    cpu.cpr_write(3, 0, 2, 0, 2, 25 | (25 << 16) | (2 << 30) | (2 << 32))
    cpu.cpr_write(3, 0, 10, 2, 0, 0xff)
    cpu.cpr_write(3, 0, 1, 0, 0, 1 | (1 << 31) | (1 << 30) | (1 << 27) | (1 << 13))
    cpu.reg_write(arm.UC_ARM64_REG_SP, stack)

    def call(name, *args, until=None):
        for i, arg in enumerate(args):
            cpu.reg_write(getattr(arm, f'UC_ARM64_REG_X{i}'), arg)
        cpu.reg_write(arm.UC_ARM64_REG_LR, stop)
        cpu.emu_start(symbols[name], stop, count=1000000)
        assert cpu.reg_read(arm.UC_ARM64_REG_PC) == (stop if until is None else until), name
        return cpu.reg_read(arm.UC_ARM64_REG_X0)

    call('_SecureDTInit', adt, len(tree))
    lookup = symbols['_SecureDTGetProperty']

    def after_trust(uc, *_):
        if bytes(uc.mem_read(uc.reg_read(arm.UC_ARM64_REG_X1), 6)) == b'AuxKC\0':
            uc.emu_stop()

    hook = cpu.hook_add(UC_HOOK_CODE, after_trust, begin=lookup, end=lookup)
    call('_arm_vm_prot_init', 0, until=lookup)
    cpu.hook_del(hook)
    assert word(symbols['_segTRUSTCACHE']) == cache_va
    assert word(symbols['_segSizeTRUSTCACHE']) == len(bundle)
    cpu.reg_write(arm.UC_ARM64_REG_SP, stack)
    call('_set_mmu_ttb_alternate', root)
    cpu.emu_start(flush, flush + 12, count=3)
    assert cpu.reg_read(arm.UC_ARM64_REG_PC) == flush + 12
    mask = 0x0000fffffffff000
    assert call('_mmu_kvtop_wpreflight', dest) == dest
    for offset in range(0, rounded, PAGE):
        address = cache_va + offset
        assert call('_mmu_kvtop', address) == cache_pa + offset
        assert call('_mmu_kvtop_wpreflight', address) == 0
        assert call('_mmu_kvtop', cache_pa + offset) == 0
        l2 = word(root + ((address >> 30) & 511) * 8) & mask
        pte = word(l2 + ((address >> 21) & 511) * 8)
        if pte & 3 == 1:
            target = (pte & mask & -BLOCK) + (address & (BLOCK - 1))
        else:
            assert pte & 3 == 3
            pte = word((pte & mask) + ((address >> 12) & 511) * 8)
            assert pte & 3 == 3
            target = pte & mask
        assert target == cache_pa + offset
        assert pte & (3 << 53) == 3 << 53 and pte & (3 << 6) == 2 << 6
    for offset in range(0, len(bundle), copy_size):
        chunk = bundle[offset:offset + copy_size]
        call('_memcpy', dest, cache_va + offset, len(chunk))
        assert bytes(cpu.mem_read(dest, len(chunk))) == chunk
    print(f'PASS: XNU consumed the TrustCache ADT property and mapped {rounded // PAGE} read-only NX pages; '
          f'{len(bundle)} bytes read back under its TTBR1 at physical base {pa:#x}')
