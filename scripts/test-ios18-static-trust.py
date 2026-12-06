#!/usr/bin/env python3
"""Check the 22H384 static module through the host packager and the board's UEFI parser."""
import ctypes
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
from unittest import TestCase

from unixnu import cli, devicetree, ipsw, payload
from unixnu.config import Context
from unixnu.util import Error


def loader_parser(tree, tmp):
    source = (tree / 'drivers/PaganiDarwinBoot/DarwinBootPkg/Driver/DarwinBoot.c').read_text()
    start = source.index('STATIC\nBOOLEAN\nValidTrustCaches (')
    end = source.index('STATIC\nEFI_STATUS\nGetMap (', start)
    code = tmp / 'loader.c'
    code.write_text("""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#define STATIC
#define CONST const
#define TRUE 1
#define FALSE 0
#define CompareMem memcmp
typedef int BOOLEAN;
typedef uint8_t UINT8;
typedef size_t UINTN;
static uint32_t U32(const void *p) { uint32_t v; memcpy(&v, p, sizeof(v)); return v; }
""" + source[start:end])
    library = tmp / 'loader.so'
    subprocess.run(['cc', '-Wall', '-Werror', '-fPIC', '-shared', code, '-o', library], check=True)
    validate = ctypes.CDLL(str(library)).ValidTrustCaches
    validate.argtypes = (ctypes.c_void_p, ctypes.c_size_t)
    validate.restype = ctypes.c_int
    return validate


def check_placement(tree, tmp, donor, bundle, adt, decode):
    size = len(bundle)
    driver = tree / 'drivers/PaganiDarwinBoot/DarwinBootPkg/Driver'
    source = (driver / 'DarwinBoot.c').read_text()
    vm = (tree / '.cache/xnu-work/osfmk/arm64/arm_vm_init.c').read_text()
    def include(name, text, begin, end):
        start = text.index(begin)
        (tmp / (name + '.inc')).write_text(text[start:text.index(end, start)])

    include('loader-types', source, 'typedef struct {', 'STATIC EFI_HANDLE')
    include('reserve-cache', source, 'STATIC\nEFI_STATUS\nReserveStaticTrustCache (', 'STATIC\nEFI_STATUS\nAllocateWindow (')
    include('adt-node', source, 'STATIC\nBOOLEAN\nAdtNode (', 'STATIC\nBOOLEAN\nValidTrustCaches (')
    include('copy-cache', source, '  if (TrustCaches != NULL) {\n    CopyMem', '  FreePool (Image);')
    include('place-cache', source, '  ArgsAddress = ALIGN_VALUE', '  ZeroMem ((VOID *)(UINTN)Address')
    include('xnu-cache', vm, '\tDTEntry memory_map;\n\tint err;\n\n\t// Device Tree portion', '\tconst DTMemoryMapRange *auxKC_range')
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from kc_image import Image
    collection = Image(donor.read_bytes())
    lowest = min(s['va'] for s in collection.segments if s['size'])
    hdrs = tree / 'refer/edk2/MdePkg/Include'
    u64 = ctypes.c_uint64
    for development in (0, 1):
        library = tmp / f'placement-{development}.so'
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-fshort-wchar', '-shared', '-fPIC',
                        f'-DDEVELOPMENT={development}', '-I', tmp, '-I', driver, '-I', hdrs, '-I', hdrs / 'AArch64',
                        Path(__file__).parent / 'fixtures/darwinboot-static-trust.c', '-o', library], check=True)
        lib = ctypes.CDLL(str(library))
        lib.plan.argtypes = (u64, ctypes.c_uint32, u64, u64, u64, u64, ctypes.POINTER(u64))
        lib.plan.restype = u64
        lib.transfer.argtypes = (u64, u64, u64, ctypes.c_void_p, u64)
        lib.protect.argtypes = (u64, u64, u64, u64, u64, ctypes.POINTER(u64))
        result = (u64 * 6)()
        region = (u64 * 2)()
        for pa in (0x980000000, 0x9bfe00000):
            for span in (56, 0x4000, 0x4001, size, 2 << 20, 16 << 20):
                assert lib.plan(lowest, 2, pa, span, 4 << 30, len(adt), result) == 0
                base, cache, args, tree_addr, ram_end, used = result
                va = base + cache - pa
                assert va == ((lowest & ~0x3fff) - span) & ~0x3fff
                assert base == va & ~0x1fffff and pa <= cache
                assert va + ((span + 0x3fff) & ~0x3fff) <= lowest
                assert pa + lowest - base < args < tree_addr < ram_end <= pa + used <= pa + (4 << 30)
                assert lib.protect(lowest, base, pa, cache, span, region) == 1
                assert tuple(region) == (va, span)
            # Replay the old trailer placement through both XNU configurations.
            assert lib.protect(lowest, base, pa, ram_end, size, region) == (0 if development else -1)
            assert tuple(region) == (0, 0)
        assert lib.plan(0x4000, 2, pa, size, 4 << 30, len(adt), result) != 0
        assert lib.plan(lowest, 2, pa, size, 4 << 20, len(adt), result) != 0
        for subtype, length in ((0, size), (2, 0)):
            assert lib.plan(lowest, subtype, pa, length, 4 << 30, len(adt), result) == 0
            assert result[0] == (lowest if subtype == 0 else lowest & ~0x1fffff)
            assert result[1] == result[4]
        # Back the planned addresses with real memory, then decode the ADT DarwinBoot handed off.
        memory = ctypes.create_string_buffer((10 << 20) + len(adt))
        pa = (ctypes.addressof(memory) + (2 << 20) - 1) & -(2 << 20)
        capacity = len(memory) - (pa - ctypes.addressof(memory))
        assert lib.plan(lowest, 2, pa, size, capacity, len(adt), result) == 0
        base, cache, _, tree_addr, _, used = result
        assert pa < cache < cache + size < tree_addr < tree_addr + len(adt) < pa + used <= pa + capacity
        ctypes.memset(cache - 1, 0xa5, size + 2)
        ctypes.memmove(tree_addr, adt, len(adt))
        assert lib.transfer(tree_addr, len(adt), cache, bundle, size)
        assert ctypes.string_at(cache - 1, size + 2) == b'\xa5' + bundle + b'\xa5'
        actual = decode(ctypes.string_at(tree_addr, len(adt)))
        handed_off = struct.unpack('<QQ', actual['/device-tree/chosen/memory-map']['TrustCache'])
        assert handed_off == (cache, size)
        assert lib.protect(lowest, base, pa, *handed_off, region) == 1
        assert tuple(region) == (base + cache - pa, size)
    print('PASS: DarwinBoot copied the FAT module, bound its address and exact length in the generated ADT, '
          'and Darwin 24 accepted the decoded property')
    print(f'PASS: RELEASE and DEVELOPMENT request read-only NX mappings for the {size}-byte static cache; '
          'two physical bases, six sizes, legacy trailer and absent cache')


def main():
    device = Path(__file__).resolve().parents[1]
    ctx = Context(cli.parser().parse_args(['status', '-D', str(device), '--os', '18', *sys.argv[1:]]))
    tree = ctx.tree
    member = ctx.board['payload']['static_trust_cache_member']
    system_member = ctx.board['payload'].get('system_trust_cache_member')
    cached = ctx.out_root / 'ipsw' / '22H384'
    static = (cached / member).read_bytes()
    system = (cached / (system_member or '094-32062-044.dmg.aea.trustcache')).read_bytes()
    bundle = payload.trust_cache_input(ctx)
    check = TestCase()
    static_mod = ipsw.im4p_payload(static, expected_type=b'trst')
    if system_member:
        system_mod = ipsw.im4p_payload(system, expected_type=b'trcs')
        expected_bundle = struct.pack('<3I', 2, 12, 12 + len(static_mod)) + static_mod + system_mod
    else:
        expected_bundle = struct.pack('<II', 1, 8) + static_mod
    check.assertEqual(bundle, expected_bundle)
    decode = runpy.run_path(str(device / 'scripts/test-adt.py'))['decode']
    adt = devicetree.generate(devicetree.compile_hardware(ctx), ctx.board,
                              unique_chip_id='123456789abcdef', trust=bundle is not None)
    check.assertEqual(decode(adt)['/device-tree/chosen/memory-map']['TrustCache'], bytes(16))
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        validate = loader_parser(tree, tmp)
        relative = Path('EFI/UniXNU/Payloads/kernel.macho.trustcache')
        staged = tmp / 'stage' / relative
        staged.parent.mkdir(parents=True)
        staged.write_bytes(bundle)
        image = tmp / 'payload.img'
        payload.write_volume(tmp / 'stage', image, 'UNIXNU', 64)
        readback = subprocess.check_output(['mtype', '-i', image, '::/' + str(relative)])
        check.assertEqual(readback, bundle)
        check.assertTrue(validate(readback, len(readback)))
        check_placement(tree, tmp, cached / 'kernelcache.decompressed', readback, adt, decode)
        for invalid in (static, system, bundle[:-1], struct.pack('<II', 1, 4) + bundle[8:]):
            check.assertFalse(validate(invalid, len(invalid)))

        ctx.out_root = tmp
        inputs = tmp / 'ipsw' / '22H384'
        inputs.mkdir(parents=True)
        original = inputs / member
        original.write_bytes(static)
        if system_member:
            (inputs / system_member).write_bytes(system)
        result = ipsw.static_trust_bundle(ctx)
        result.write_bytes(bundle[:-1])
        check.assertEqual(payload.trust_cache_input(ctx), bundle)
        original.write_bytes(system)
        with check.assertRaises(Error):
            payload.trust_cache_input(ctx)
        check.assertEqual(result.read_bytes(), bundle)
        if system_member:
            original.write_bytes(static)
            (inputs / system_member).write_bytes(static)
            with check.assertRaises(Error):
                payload.trust_cache_input(ctx)
            (inputs / system_member).write_bytes(system)
        for option in ('trust_cache', 'owner_trust_cache'):
            setattr(ctx.args, option, str(original))
            with check.assertRaises(Error):
                payload.trust_cache_input(ctx)
            setattr(ctx.args, option, None)
    print(f'PASS: 22H384 trust cache bundle ({2 if system_member else 1} modules, {len(bundle)} bytes), FAT readback, ADT and DarwinBoot')


if __name__ == '__main__':
    main()
