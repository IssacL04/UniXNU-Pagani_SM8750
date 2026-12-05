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


def main():
    device = Path(__file__).resolve().parents[1]
    ctx = Context(cli.parser().parse_args(['status', '-D', str(device), '--os', '18', *sys.argv[1:]]))
    tree = ctx.tree
    member = ctx.board['payload']['static_trust_cache_member']
    cached = ctx.out_root / 'ipsw' / '22H384'
    static = (cached / member).read_bytes()
    system = (cached / '094-32062-044.dmg.aea.trustcache').read_bytes()
    bundle = payload.trust_cache_input(ctx)
    check = TestCase()
    check.assertEqual(bundle, struct.pack('<II', 1, 8) + ipsw.im4p_payload(static, expected_type=b'trst'))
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
        for invalid in (static, system, bundle[:-1], struct.pack('<II', 1, 4) + bundle[8:]):
            check.assertFalse(validate(invalid, len(invalid)))

        ctx.out_root = tmp
        inputs = tmp / 'ipsw' / '22H384'
        inputs.mkdir(parents=True)
        original = inputs / member
        original.write_bytes(static)
        result = ipsw.static_trust_bundle(ctx)
        result.write_bytes(bundle[:-1])
        check.assertEqual(payload.trust_cache_input(ctx), bundle)
        original.write_bytes(system)
        with check.assertRaises(Error):
            payload.trust_cache_input(ctx)
        check.assertEqual(result.read_bytes(), bundle)
        for option in ('trust_cache', 'owner_trust_cache'):
            setattr(ctx.args, option, str(original))
            with check.assertRaises(Error):
                payload.trust_cache_input(ctx)
            setattr(ctx.args, option, None)
    print(f'PASS: 22H384 static trust cache, {len(bundle)} bytes, FAT readback, ADT and DarwinBoot')


if __name__ == '__main__':
    main()
