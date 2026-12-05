#!/usr/bin/env python3
"""Pass a generated PKX110 ADT through DarwinBoot's DRAM and boot entropy handoff on the host."""
import ctypes
import hashlib
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile

from unixnu import cli, devicetree, payload
from unixnu.config import Context


def loader(tree, work):
    driver = tree / 'drivers/PaganiDarwinBoot/DarwinBootPkg/Driver'
    source = (driver / 'DarwinBoot.c').read_text()
    parser = source[source.index('STATIC\nEFI_STATUS\nFillRandomSeed ('):source.index('STATIC\nBOOLEAN\nValidTrustCaches (')]
    parse_call = source[source.index('  if (!AdtNode (Tree, TreeSize'):source.index('  if (KeepPacked &&')]
    args_fields = source[source.index('  Args->PhysicalBase ='):source.index('  Args->TopOfKernelData =')]
    copy = source[source.index('  CopyMem ((VOID *)(UINTN)TreeAddress, Tree, TreeSize);'):]
    copy = copy[:copy.index('  if (Request->Ramdisk != NULL)')]
    (work / 'loader-functions.inc').write_text(parser)
    (work / 'loader-handoff.inc').write_text(parse_call + args_fields + copy)
    cleanup = source[source.index('Fail:\n  if (GeneratedSeed'):source.index('  if (Root != NULL)')]
    (work / 'loader-seed-cleanup.inc').write_text(cleanup.removeprefix('Fail:\n'))
    xnu = tree / '.cache/xnu-work'
    pe = (xnu / 'pexpert/gen/pe_gen.c').read_text()
    prng = (xnu / 'osfmk/prng/prng_random.c').read_text()
    read_seed = pe[pe.index('uint32_t\nPE_get_random_seed('):pe.index('unsigned char appleClut8')]
    consume = prng[prng.index('static void\nwide_hash('):prng.index('#if defined(__x86_64__)', prng.index('bootseed_init_bootloader('))]
    definitions = []
    for path, name in (('EXTERNAL_HEADERS/corecrypto/ccsha2.h', 'CCSHA256_BLOCK_SIZE'),
                       ('libkern/libkern/crypto/sha2.h', 'SHA256_BLOCK_LENGTH'),
                       ('osfmk/prng/prng_random.c', 'SEED_SIZE')):
        definitions.append(next(line for line in (xnu / path).read_text().splitlines()
                                if line.split()[:2] == ['#define', name]))
    (work / 'xnu-bootseed.inc').write_text('\n'.join([*definitions, read_seed, consume]))
    code = Path(__file__).parent / 'fixtures/darwinboot-handoff.c'
    include = tree / 'refer/edk2/MdePkg/Include'
    lib = work / 'handoff.so'
    subprocess.run(['cc', '-shared', '-fPIC', '-fshort-wchar', '-Wall', '-Werror', '-I', include,
                    '-I', include / 'X64', '-I', driver, '-I', work, code, '-lcrypto', '-o', lib], check=True)
    compiled = ctypes.CDLL(str(lib))
    handoff = compiled.handoff
    handoff.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint64,
                        ctypes.POINTER(ctypes.c_uint64), ctypes.c_int, ctypes.c_uint8]
    handoff.restype = ctypes.c_size_t
    compiled.consume_seed.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
    compiled.consume_seed.restype = None
    return handoff, compiled.consume_seed


def main():
    device = Path(__file__).resolve().parents[1]
    decode = runpy.run_path(str(device / 'scripts/test-adt.py'))['decode']
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for version in ('18', '17'):
            ctx = Context(cli.parser().parse_args(['status', '-D', str(device), '--os', version, *sys.argv[1:]]))
            dtb = devicetree.compile_hardware(ctx)
            adt = devicetree.generate(dtb, ctx.board, unique_chip_id='123456789abcdef', trust=True)
            if version == '18':
                handoff, consume_seed = loader(ctx.tree, work)
                stage = work / 'stage'
                stage.mkdir()
                (stage / 'kernel.macho.adt').write_bytes(adt)
                image = work / 'payload.img'
                payload.write_volume(stage, image, 'UNIXNU', 64)
                readback = subprocess.check_output(['mtype', '-i', image, '::/kernel.macho.adt'])
                assert readback == adt
                adt = readback
            original = decode(adt)
            chosen = '/device-tree/chosen'
            fixed = (0x980000000, 0x180000000)
            keys = ('dram-base', 'dram-size')
            initial = tuple(struct.unpack('<Q', original[chosen][key])[0] for key in keys)
            assert initial == ((0, 0) if version == '18' else fixed)
            request = 'darwinboot-random-seed'
            if version == '18':
                assert original[chosen][request] == bytes(64) and 'random-seed' not in original[chosen]
            else:
                assert request not in original[chosen] and any(original[chosen]['random-seed'])
            for sequence, base in enumerate((0x980000000, 0x980200000, 0xa00000000), 1):
                output = ctypes.create_string_buffer(len(adt))
                args = (ctypes.c_uint64 * 4)()
                scenario = 0 if version == '18' else 1
                assert handoff(adt, len(adt), output, base, args, scenario, sequence) == 0
                assert list(args) == [base, 4 << 30, 4 << 30, int(version == '18')]
                expected = {**original, chosen: original[chosen].copy()}
                for key, value in zip(keys, args[:2] if version == '18' else fixed):
                    expected[chosen][key] = struct.pack('<Q', value)
                if version == '18':
                    del expected[chosen][request]
                    expected[chosen]['random-seed'] = bytes(range(sequence, sequence + 64))
                actual = decode(output.raw)
                assert actual == expected
                if version == '18':
                    seed = ctypes.create_string_buffer(actual[chosen]['random-seed'], 64)
                    digest = ctypes.create_string_buffer(64)
                    value = seed.raw
                    consume_seed(seed, len(seed), digest)
                    assert seed.raw == bytes(64)
                    assert digest.raw == b''.join(hashlib.sha256(value + bytes([i])).digest() for i in (0, 1))
            if version == '18':
                for scenario, reads, error in ((1, 0, 14), (2, 1, 7), (3, 1, 7)):
                    output = ctypes.create_string_buffer(len(adt))
                    status = handoff(adt, len(adt), output, base, args, scenario, 1)
                    assert status == ((1 << (8 * ctypes.sizeof(ctypes.c_size_t) - 1)) | error)
                    assert args[3] == reads and decode(output.raw)[chosen][request] == bytes(64)
                damaged = bytearray(adt)
                slot = damaged.index(request.encode() + bytes(32 - len(request))) + 36
                damaged[slot] = 1
                status = handoff(bytes(damaged), len(adt), output, base, args, 0, 1)
                assert status == ((1 << (8 * ctypes.sizeof(ctypes.c_size_t) - 1)) | 33)
                assert args[3] == 0 and decode(output.raw)[chosen][request] == bytes(64)
                print('PASS: Darwin 24 digested and erased each 64-byte seed. Missing RNG, partial read, zero output and damaged reservation refused')
            print(f'PASS: {ctx.board["os"]["name"]} DRAM handoff at three allocator addresses')


if __name__ == '__main__':
    main()
