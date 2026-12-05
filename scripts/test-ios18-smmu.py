#!/usr/bin/env python3
"""Read the SMMU resources back from a PKX110 FAT payload and exercise the ArmCpu SPI implementation."""
from pathlib import Path
import json
import re
import runpy
import struct
import subprocess
import sys
import tempfile

from unixnu import cli, devicetree, payload
from unixnu.config import Context

DEVICE = Path(__file__).resolve().parents[1]


def cells(raw):
    return struct.unpack(f'<{len(raw) // 4}I', raw)


def board_adt(ctx):
    return devicetree.generate(devicetree.compile_hardware(ctx), ctx.board, unique_chip_id='123456789abcdef')


def check_handoff(nodes, stock):
    bus = '/device-tree/arm-io/'
    smmu, gic, ipcc = (nodes[bus + name] for name in ('apps-smmu', 'intc', 'ipcc'))
    live, = (n for n in stock.walk() if n.name == 'apps-smmu@15000000')
    mailbox, = (n for n in stock.walk() if n.name == 'qcom,ipcc@406000')
    handles = {n.scalar('phandle'): n for n in stock.walk() if 'phandle' in n.properties}
    bus_start, base, span = struct.unpack('<3Q', nodes[bus.rstrip('/')]['ranges'])
    for target, source in ((smmu, live), (ipcc, mailbox)):
        assert source.strings('compatible')[0].encode() in target['compatible'].split(b'\0')
        assert target['interrupt-parent'] == gic['phandle']
        ancestor = source
        while ancestor and 'interrupt-parent' not in ancestor.properties:
            ancestor = ancestor.parent
        assert handles[ancestor.scalar('interrupt-parent')].strings('compatible') == ['arm,gic-v3']
        assert gic['compatible'] == b'arm,gic-v3\0'
        assert cells(target['interrupts']) == tuple(source.cells('interrupts'))
        offset, size = struct.unpack('<2Q', target['reg'])
        assert bus_start <= offset and offset + size <= bus_start + span
        assert [(base + offset - bus_start, size)] == devicetree.registers(source)
    for key in ('#global-interrupts', 'qcom,handoff-smrs', 'qcom,actlr'):
        assert cells(smmu[key]) == tuple(live.cells(key))
    assert cells(smmu['#global-interrupts']) == (1,)
    assert cells(smmu['qcom,handoff-smrs']) == (0x800, 2)
    assert len(smmu['qcom,actlr']) == 41 * 12
    for key in ('qcom,use-3-lvl-tables', 'dma-coherent'):
        assert smmu[key] == live.properties[key] == b''
    irqs = cells(smmu['interrupts'])
    assert len(irqs) == 113 * 3 and len(set(irqs[1::3])) == 113
    assert set(irqs[::3]) == {0} and set(irqs[2::3]) == {4}
    assert cells(ipcc['#mbox-cells']) == (2,)
    assert cells(ipcc['interrupts']) == (0, 229, 4)
    assert gic['phandle'] != bytes(4)
    assert gic['AAPL,phandle'] == gic['phandle']
    wrapper, = (n for n in stock.walk() if n.name == 'qcom,qupv3_1_geni_se@ac0000')
    group = nodes[bus + 'qup1-dma']
    assert group['AAPL,phandle'] == group['phandle'] != nodes[bus + 'adsp-sensor-dma']['AAPL,phandle']
    engines = {'qup1-i2c0': 'i2c@a80000', 'qup1-i2c3': 'i2c@a8c000', 'qup1-spi4': 'spi@a90000',
               'qup1-spi5': 'spi@a94000', 'qup1-uart7': 'qcom,qup_uart@a9c000'}
    active = {n.name: n for n in wrapper.children if n.enabled()}
    assert set(engines.values()) == set(active)
    resources = {name: active[stock_name] for name, stock_name in engines.items()}
    resources['qup1-dma'] = wrapper
    for name, source in resources.items():
        target = nodes[bus + name]
        offset, size = struct.unpack('<QQ', target['reg'])
        assert bus_start <= offset and offset + size <= bus_start + span
        assert [(base + offset - bus_start, size)] == devicetree.registers(source)
        assert source.strings('compatible')[0].encode() in target['compatible'].split(b'\0')
        if name in engines:
            assert target['iommu-parent'] == group['phandle'] and target['interrupt-parent'] == gic['phandle']
            assert cells(target['interrupts']) == tuple(source.cells('interrupts'))
    assert cells(group['iommus']) == (cells(smmu['phandle'])[0], *wrapper.cells('iommus')[1:])
    print('PASS: FAT readback matches PKX110 register windows, fault interrupt order, firmware handoff and 41 ACTLR entries', flush=True)
    other_irqs = b''.join(nodes[bus + name]['interrupts'] for name in ('usb-device', *engines))
    return [gic['phandle'], smmu['interrupt-parent'], smmu['interrupts'], ipcc['interrupts'], other_irqs]


def kernel_routines(source, names):
    methods = []
    for name in names:
        match = re.search(r'^[^\n{};]+\n' + re.escape(name) + r'\([^;{]*\)\n\{.*?^\}', source, re.M | re.S)
        if not match:
            raise ValueError(f'Selected XNU source is missing {name}')
        methods.append(match.group())
    return '\n'.join(methods)


def check_iokit(temp, tree, nodes):
    kernel = tree / '.cache/xnu-work/iokit'
    dt = (kernel / 'Kernel/IODeviceTreeSupport.cpp').read_text()
    mapper = (kernel / 'Kernel/IOMapper.cpp').read_text()
    fixture = (DEVICE / 'scripts/fixtures/ios18-iokit-providers.cpp').read_text()
    dt_names = ['AddPHandle', 'FindPHandle', 'GetUInt32', 'IODTFindInterruptParent',
                'IODTInterruptControllerName', 'IODTGetICellCounts', 'IODTMapOneInterrupt']
    fixture = fixture.replace('/* KERNEL INTERRUPT ROUTINES */', kernel_routines(dt, dt_names))
    fixture = fixture.replace('/* KERNEL MAPPER ROUTINES */', kernel_routines(mapper, ['IOMapper::start', 'IOMapper::copyMapperForDeviceWithIndex']))
    keys = dict(re.findall(r'(gIODT\w+Key)\s*=\s*OSSymbol::withCStringNoCopy\(\s*"([^"]+)"', dt))
    header = (kernel / 'IOKit/IOKitKeys.h').read_text()
    keys['gIOMapperIDKey'] = re.search(r'#define\s+kIOMapperIDKey\s+"([^"]+)"', header).group(1)
    declarations = [f'static auto *{key} = OSSymbol::withCString({json.dumps(value)});'
                    for key, value in keys.items() if key in fixture]
    fixture = fixture.replace('/* KERNEL KEYS */', '\n'.join(declarations))
    properties = []
    for path, props in nodes.items():
        if not path.startswith('/device-tree/arm-io/'):
            continue
        for k in ('AAPL,phandle', 'phandle', 'reg', 'interrupts', 'interrupt-parent', 'interrupt-controller',
                  '#interrupt-cells', '#address-cells', 'iommu-parent', 'iommu-id'):
            if k in props:
                words = ', '.join(str(v) for v in cells(props[k]))
                properties.append(f'devices[{json.dumps(path.split("/")[-1])}].data({json.dumps(k)}, {{{words}}});')
    source = temp / 'iokit.cpp'
    source.write_text(fixture.replace('/* FAT PROPERTIES */', '\n'.join(properties)))
    exe = temp / 'iokit'
    subprocess.run(['c++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all', source, '-o', exe], check=True)
    subprocess.run([exe], timeout=30, check=True)


def exercise(temp, tree, data, kernel):
    cpu = tree / 'drivers/PaganiArmCpu'
    source = (cpu / 'ArmCpu.cpp').read_text()
    registry = source[source.index('enum { kFirstSpi'):source.index('static uint64_t gBootAffinity')]
    pieces = [registry]
    for name in ('spiIpiConfigure', 'decodeGicSpi', 'armcpu_spi_resolve', 'claimSpi', 'configureSpi',
                 'armcpu_spi_attach', 'armcpu_spi_count', 'dispatchPeripheralSpi'):
        match = re.search(r'^(?:static|extern "C")[^\n]+\b' + name + r' \([^;{]*\)\n\{.*?^\}', source, re.M | re.S)
        if not match:
            raise ValueError(f'Selected ArmCpu source is missing {name}')
        pieces.append(match.group())
    pieces.append(source[source.index('class PaganiGicInterruptController :'):source.rindex('#endif')])
    code = '\n'.join(pieces).replace('__asm__ volatile ("dsb sy" ::: "memory");',
                                       'std::atomic_thread_fence(std::memory_order_seq_cst);')
    fixture = (DEVICE / 'scripts/fixtures/pagani-spi-routing.cpp').read_text()
    service = (kernel / 'Kernel/IOService.cpp').read_text()
    names = ('resolveInterrupt', 'lookupInterrupt', 'registerInterrupt', 'unregisterInterrupt',
             'getInterruptType', 'enableInterrupt', 'disableInterrupt', 'causeInterrupt')
    fixture = fixture.replace('/* KERNEL SERVICE ROUTINES */', kernel_routines(service, ['IOService::' + name for name in names]))
    dt = (kernel / 'Kernel/IODeviceTreeSupport.cpp').read_text()
    fixture = fixture.replace('/* KERNEL CONTROLLER NAME */', kernel_routines(dt, ['IODTInterruptControllerName']))
    adsp_dir = tree / 'drivers/PaganiAdsp'
    adsp = (adsp_dir / 'PaganiAdsp.cpp').read_text()
    fixture = fixture.replace('/* ADSP REGISTER CONSTANTS */', re.search(r'enum : uint32_t \{.*?^\};', adsp, re.M | re.S).group())
    irq = adsp[adsp.index('#if defined(PAGANI_ADSP_DARWIN24)\nvoid ipccIrq'):adsp.index('// ---- the PaganiAdspOps')]
    doorbells = adsp[adsp.index('#if defined(PAGANI_ADSP_DARWIN24)\nIOReturn releaseIpccInterrupt'):adsp.index('void opSurvey')]
    fixture = fixture.replace('/* ADSP DOORBELL ROUTINES */', irq + doorbells)
    test = temp / 'routing.cpp'
    test.write_text(fixture.replace('/* PRODUCTION ROUTINES */', code))
    exe = temp / 'routing'
    subprocess.run(['c++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all', '-pthread', '-I', cpu, '-I', adsp_dir, test, '-o', exe], check=True)
    files = []
    for name, value in zip(('gic', 'parent', 'smmu', 'ipcc', 'other-irqs'), data):
        path = temp / name
        path.write_bytes(value)
        files.append(path)
    subprocess.run([exe, *files], timeout=30, check=True)


def main():
    ctx = Context(cli.parser().parse_args(['status', '-D', str(DEVICE), '--os', '18', *sys.argv[1:]]))
    decode = runpy.run_path(str(DEVICE / 'scripts/test-adt.py'))['decode']
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        stage = temp / 'stage'
        stage.mkdir()
        (stage / 'kernel.macho.adt').write_bytes(board_adt(ctx))
        image = temp / 'payload.img'
        payload.write_volume(stage, image, 'UNIXNU', 64)
        nodes = decode(subprocess.check_output(['mtype', '-i', image, '::/kernel.macho.adt']))
        live = devicetree.read_fdt((DEVICE / 'sysinfo/live.dtb').read_bytes())
        exercise(temp, ctx.tree, check_handoff(nodes, live), ctx.tree / '.cache/xnu-work/iokit')
        check_iokit(temp, ctx.tree, nodes)


if __name__ == '__main__':
    main()
