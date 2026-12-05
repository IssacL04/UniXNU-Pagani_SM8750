#!/usr/bin/env python3
"""Pass a generated PKX110 ADT through DarwinBoot's DRAM handoff on the host."""
import ctypes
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
    parser = source[source.index('STATIC\nBOOLEAN\nAdtNode ('):source.index('STATIC\nBOOLEAN\nValidTrustCaches (')]
    parse_call = source[source.index('  if (!AdtNode (Tree, TreeSize'):source.index('  if (KeepPacked &&')]
    args_fields = source[source.index('  Args->PhysicalBase ='):source.index('  Args->TopOfKernelData =')]
    copy = source[source.index('  CopyMem ((VOID *)(UINTN)TreeAddress, Tree, TreeSize);'):]
    copy = copy[:copy.index('  if (Request->Ramdisk != NULL)')]
    code = work / 'handoff.c'
    code.write_text('''
#include <Uefi.h>
#include <string.h>
#include "BootArgs.h"
#include "WindowSize.h"
#define ScanMem8(p,n,v) memchr(p,v,n)
#define AsciiStrCmp strcmp
#define CompareMem memcmp
#define CopyMem memcpy
static UINT32 U32(const void *p) { UINT32 v; memcpy(&v,p,sizeof(v)); return v; }
static UINT64 U64(const void *p) { UINT64 v; memcpy(&v,p,sizeof(v)); return v; }
static void WriteUnaligned64(UINT64 *p, UINT64 v) { memcpy(p,&v,sizeof(v)); }
''' + parser + '''
EFI_STATUS handoff(void *Tree, UINTN TreeSize, UINTN TreeAddress, UINT64 Address, UINT64 observed[3]) {
    UINTN Offset = 0, RamdiskOffset = MAX_UINTN, TrustCacheOffset = MAX_UINTN;
    UINTN DramOffsets[2] = {MAX_UINTN, MAX_UINTN};
    UINT64 WindowSize = 0;
    BOOLEAN KeepPacked = FALSE;
    EFI_STATUS Status;
    DARWIN_BOOT_ARGS args = {0}, *Args = &args;
''' + parse_call + args_fields + copy + '''
    observed[0] = Args->PhysicalBase;
    observed[1] = Args->MemorySize;
    observed[2] = Args->MemorySizeActual;
    return EFI_SUCCESS;
Fail:
    return Status;
}
''')
    include = tree / 'refer/edk2/MdePkg/Include'
    lib = work / 'handoff.so'
    subprocess.run(['cc', '-shared', '-fPIC', '-fshort-wchar', '-Wall', '-Werror', '-I', include,
                    '-I', include / 'X64', '-I', driver, code, '-o', lib], check=True)
    handoff = ctypes.CDLL(str(lib)).handoff
    handoff.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint64,
                        ctypes.POINTER(ctypes.c_uint64)]
    handoff.restype = ctypes.c_size_t
    return handoff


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
                handoff = loader(ctx.tree, work)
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
            for base in (0x980000000, 0x980200000, 0xa00000000):
                output = ctypes.create_string_buffer(len(adt))
                args = (ctypes.c_uint64 * 3)()
                assert handoff(adt, len(adt), output, base, args) == 0
                assert list(args) == [base, 4 << 30, 4 << 30]
                expected = {**original, chosen: original[chosen].copy()}
                for key, value in zip(keys, args[:2] if version == '18' else fixed):
                    expected[chosen][key] = struct.pack('<Q', value)
                assert decode(output.raw) == expected
            print(f'PASS: {ctx.board["os"]["name"]} DRAM handoff at three allocator addresses')


if __name__ == '__main__':
    main()
