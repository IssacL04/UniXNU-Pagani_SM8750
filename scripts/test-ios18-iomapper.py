#!/usr/bin/env python3
"""Host ASan/UBSan + arm64e archive + ADT verification for PaganiAppsSmmu and PaganiSmmuMapper."""
import argparse
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

from unixnu import cli, devicetree
from unixnu.config import Context

DEVICE = Path(__file__).resolve().parents[1]


def run_asan_suite(tree):
    armsmmu = tree / 'kits/ArmSmmu4K'
    smmu = DEVICE / 'modules/Pagani/drivers/PaganiSmmu'
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        c_flags = ['-std=c11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                   '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                   '-I', str(armsmmu), '-I', str(smmu)]
        objs = []
        for src in (armsmmu / 'ArmSmmu4K.c', armsmmu / 'ArmSmmu4KContext.c',
                    armsmmu / 'ArmSmmu4KProgram.c', armsmmu / 'ArmSmmu4KLive.c',
                    smmu / 'PaganiSmmuCore.c'):
            obj = tmp / (src.stem + '.o')
            subprocess.run(['clang', *c_flags, '-c', str(src), '-o', str(obj)], check=True)
            objs.append(str(obj))
        exe = tmp / 'smmu_host'
        subprocess.run(['clang++', '-std=c++17', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        '-I', str(armsmmu), '-I', str(smmu),
                        str(smmu / 'Test/smmu_host.cpp'), *objs, '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=30)


def check_archive(tree):
    archive = tree / 'build/pagani-smmu/libPaganiSmmu.a'
    if not archive.is_file():
        raise RuntimeError(f'Missing {archive}; build the Darwin 24 kernel first')
    defined = set(
        line.split()[-1]
        for line in subprocess.check_output(['llvm-nm', '--defined-only', str(archive)], text=True).splitlines()
        if len(line.split()) >= 2
    )
    required = {
        '__ZN14PaganiAppsSmmu10gMetaClassE',
        '__ZN16PaganiSmmuMapper10gMetaClassE',
        '__ZN16PaganiSmmuMapper13iovmMapMemoryEP18IOMemoryDescriptoryyjPK21IODMAMapSpecificationP12IODMACommandPK16IODMAMapPageListPySA_',
        '__ZN16PaganiSmmuMapper15iovmUnmapMemoryEP18IOMemoryDescriptorP12IODMACommandyy',
        '__ZN16PaganiSmmuMapper10iovmInsertEjyyyy',
        '__ZN16PaganiSmmuMapper20mapToPhysicalAddressEy',
        '__ZNK16PaganiSmmuMapper11getPageSizeEv',
        '_pagani_smmu_init',
        '_pagani_smmu_domain_create',
    }
    missing = required - defined
    if missing:
        raise RuntimeError(f'{archive} missing expected symbols: {sorted(missing)}')
    print(f'PASS: {archive.name} defines PaganiAppsSmmu, PaganiSmmuMapper (all IOMapper virtuals) and ArmSmmu4K core')


def check_adt_and_personalities(ctx):
    adt = devicetree.generate(devicetree.compile_hardware(ctx), ctx.board, unique_chip_id='123456789abcdef')
    nodes = runpy.run_path(str(DEVICE / 'scripts/test-adt.py'))['decode'](adt)
    for name in ('apps-smmu', 'qup1-dma', 'adsp-sensor-dma', 'usb-device'):
        path = f'/device-tree/arm-io/{name}'
        assert path in nodes, f'Missing {path} in 22H384 ADT'
    patch = (DEVICE / 'profiles/os/ios-18.7.11-22H384/patches/xnu/pagani-iokit-personalities.patch').read_text()
    for token in ("'IOClass'         = PaganiAppsSmmu;", "'IONameMatch'     = 'apps-smmu';",
                  "'IOClass'         = PaganiSmmuMapper;", "'IONameMatch'     = 'qup1-dma';",
                  "'IONameMatch'     = 'adsp-sensor-dma';", "'IONameMatch'     = 'usb-device';"):
        assert token in patch, f'Missing personality token {token}'
    print('PASS: 22H384 ADT and KernelConfigTables match apps-smmu, qup1-dma, adsp-sensor-dma and usb-device')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path)
    args, extra = parser.parse_known_args()
    ctx = Context(cli.parser().parse_args(['status', '-D', str(DEVICE), '--os', '18', *extra]))
    tree = (args.tree or ctx.tree).resolve()
    run_asan_suite(tree)
    check_adt_and_personalities(ctx)
    if (tree / 'build/pagani-smmu/libPaganiSmmu.a').is_file():
        check_archive(tree)


if __name__ == '__main__':
    main()
