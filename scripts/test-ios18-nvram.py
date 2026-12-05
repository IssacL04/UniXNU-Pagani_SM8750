#!/usr/bin/env python3
"""Read the PKX110 FAT's NVRAM with Darwin 24's CHRP parser and exercise platform matching."""
from pathlib import Path
import re
import runpy
import struct
import subprocess
import sys
import tempfile

from unixnu import cli, devicetree, payload
from unixnu.config import Context


def between(source, start, end):
    begin = source.index(start)
    return source[begin:source.index(end, begin)]


def main():
    scripts = Path(__file__).resolve().parent
    ctx = Context(cli.parser().parse_args(['status', '-D', str(scripts.parent), '--os', '18', *sys.argv[1:]]))
    kernel = ctx.tree / '.cache/xnu-work/iokit/Kernel'
    nvram = (kernel / 'IONVRAM.cpp').read_text()
    chrp = (kernel / 'IONVRAMCHRPHandler.cpp').read_text()
    platform = (ctx.tree / 'drivers/PaganiArmDTPlatform/ArmDTPlatform.cpp').read_text()
    parser = '\n'.join([
        between(nvram, 'enum NVRAMVersion {', '};') + '};',
        between(chrp, '#define NVRAM_CHRP_APPLE_HEADER_NAME', 'typedef struct {'),
        between(chrp, 'static const char *\nget_bank_version_string', 'static void\nnvram_set_apple_header'),
        between(chrp, 'static NVRAMVersion\nvalidateNVRAMVersion', 'IONVRAMCHRPHandler::~'),
    ])
    read_bank = between(chrp, 'IOReturn\nIONVRAMCHRPHandler::unserializeImage', 'IOReturn\nIONVRAMCHRPHandler::unserializeVariables')
    boot_check = between(platform, 'static bool hasBootNVRAM', '\n#else')
    exclusions = between(platform, 'const char *ArmDTPlatform::excludeList', '\n#if VERSION_MAJOR >= 24\nstatic')
    configure = between(platform, 'bool ArmDTPlatform::configure', '  unsigned platformStage')
    archive = ctx.tree / 'build/armdt-platform/libArmDTPlatform.a'
    obj = subprocess.check_output(['llvm-ar', 'p', archive, 'ArmDTPlatform.o'])
    assert b'options-common\0' in obj and b'nvram-proxy-data\0' not in obj
    cleanup, = re.findall(r'#if defined\(RELEASE\)\s*(if \(entry != nullptr\) \{\s*entry->removeProperty\(proxyDataKey\);\s*\})\s*#endif', nvram)
    enumeration = (kernel / 'IODeviceTreeSupport.cpp').read_text()
    selection = between(enumeration, 'if (keys) {\n\t\t\t\t\tcmp = IODTMatchNubWithKeys',
                        '\n\t\t\t}\n\t\t} while (!iter->isValid())')

    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        stage = work / 'stage'
        stage.mkdir()
        adt = devicetree.generate(devicetree.compile_hardware(ctx), ctx.board, unique_chip_id='123456789abcdef')
        (stage / 'kernel.macho.adt').write_bytes(adt)
        volume = work / 'payload.img'
        payload.write_volume(stage, volume, 'UNIXNU', 64)
        decode = runpy.run_path(str(scripts / 'test-adt.py'))['decode']
        nodes = decode(subprocess.check_output(['mtype', '-i', volume, '::/kernel.macho.adt']))
        chosen = nodes['/device-tree/chosen']
        bank = chosen['nvram-proxy-data']
        assert struct.unpack('<I', chosen['nvram-bank-size']) == (len(bank),)
        assert struct.unpack('<I', chosen['nvram-bank-count']) == (1,)
        assert struct.unpack('<I', chosen['nvram-current-bank']) == (0,)
        (work / 'bank').write_bytes(bank)
        inputs = [name.rsplit('/', 1)[1] for name in nodes if name.count('/') == 2]
        assert {'options', 'chosen', 'cpus', 'arm-io', 'defaults'} <= set(inputs)
        children = [name.rsplit('/', 1)[1] for name in nodes
                    if name.startswith(('/device-tree/cpus/', '/device-tree/arm-io/')) and name.count('/') == 3]
        assert set(f'cpu{i}' for i in range(8)) <= set(children) and 'intc' in children
        for name, code in [('chrp-format', parser), ('chrp-read', read_bank), ('boot-check', boot_check),
                           ('configure-inputs', configure + '  return true;\n}'),
                           ('exclusions', exclusions), ('release-cleanup', cleanup), ('dt-selection', selection)]:
            (work / (name + '.inc')).write_text(code)
        for mode in ('DEVELOPMENT', 'RELEASE'):
            binary = work / mode
            subprocess.run(['c++', '-std=c++17', '-Wall', '-Werror', '-D' + mode, '-I', work,
                            scripts / 'fixtures/ios18-nvram.cpp', '-o', binary], check=True)
            subprocess.run([binary, work / 'bank', str(len(inputs)), *inputs, *children], check=True)
            print(f'PASS: {mode} read {len(bank)} CHRP bytes, kept /options out of generic nub creation, '
                  f'{len(inputs) - 1} other top-level nodes and {len(children)} CPU/bus children eligible')


if __name__ == '__main__':
    main()
