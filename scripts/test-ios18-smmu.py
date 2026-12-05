#!/usr/bin/env python3
"""Read the SMMU resources back from a PKX110 FAT payload and exercise the ArmCpu SPI implementation."""
from pathlib import Path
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
    print('PASS: FAT readback matches PKX110 register windows, fault interrupt order, firmware handoff and 41 ACTLR entries', flush=True)
    return [gic['phandle'], smmu['interrupt-parent'], smmu['interrupts'], ipcc['interrupts']]


def exercise(temp, tree, data):
    cpu = tree / 'drivers/PaganiArmCpu'
    source = (cpu / 'ArmCpu.cpp').read_text()
    registry = source[source.index('enum { kFirstSpi'):source.index('static uint64_t gBootAffinity')]
    routines = [registry]
    for name in ('spiIpiConfigure', 'armcpu_spi_resolve', 'armcpu_spi_attach', 'armcpu_spi_count', 'dispatchPeripheralSpi'):
        routines.append(re.search(r'^(?:static|extern "C")[^\n]+\b' + name + r' \([^;{]*\)\n\{.*?^\}', source, re.M | re.S).group())
    code = '\n'.join(routines).replace('__asm__ volatile ("dsb sy" ::: "memory");',
                                       'std::atomic_thread_fence(std::memory_order_seq_cst);')
    fixture = (DEVICE / 'scripts/fixtures/pagani-spi-routing.cpp').read_text()
    test = temp / 'routing.cpp'
    test.write_text(fixture.replace('/* PRODUCTION ROUTINES */', code))
    exe = temp / 'routing'
    subprocess.run(['c++', '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all', '-pthread', '-I', cpu, test, '-o', exe], check=True)
    files = []
    for name, value in zip(('gic', 'parent', 'smmu', 'ipcc'), data):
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
        exercise(temp, ctx.tree, check_handoff(nodes, live))


if __name__ == '__main__':
    main()
