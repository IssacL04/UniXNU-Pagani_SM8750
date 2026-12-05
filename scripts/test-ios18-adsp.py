#!/usr/bin/env python3
"""Check the native ADSP build against the captured PKX110 wiring and its actual kernel clients."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--dtb', type=Path, required=True)
    parser.add_argument('--linked', action='store_true', help='expect ADSP startup and the battery GLINK client')
    args = parser.parse_args()
    tree = args.tree.resolve()
    sys.path.insert(0, str(tree / 'scripts'))
    from unixnu.devicetree import read_fdt, registers

    root = read_fdt(args.dtb.read_bytes())
    nodes = list(root.walk())
    handles = {n.scalar('phandle'): n for n in nodes if 'phandle' in n.properties}

    def one(compatible):
        node, = (n for n in nodes if compatible in n.strings('compatible') and n.enabled())
        return node

    dsp = one('qcom,sun-adsp-pas')
    assert dsp.strings('firmware-name') == ['adsp.mdt', 'adsp_dtb.mdt']
    image, dtb = [handles[h] for h in dsp.cells('memory-region')]
    assert all('no-map' in n.properties for n in (image, dtb))
    smem = one('qcom,smem')
    lock, index = smem.cells('hwlocks')
    syscon, offset, stride = handles[lock].cells('syscon')
    (base, size), = registers(handles[syscon])
    assert offset + index * stride + 4 <= size
    glink, = (n for n in dsp.children if n.strings('transport') == ['smem'])
    smp, = (n for n in nodes if 'qcom,smp2p' in n.strings('compatible') and
            n.cells('qcom,remote-pid') == glink.cells('qcom,remote-pid'))
    assert smp.cells('qcom,local-pid') == [0]
    in_item, out_item = smp.cells('qcom,smem')
    glink_box, client, glink_signal = glink.cells('mboxes')
    smp_box, smp_client, smp_signal = smp.cells('mboxes')
    ipcc = handles[glink_box]
    assert ipcc is handles[smp_box] and 'qcom,ipcc' in ipcc.strings('compatible') and smp_client == client
    gic, spi, trigger = ipcc.cells('interrupts')
    assert (gic, trigger) == (0, 4)
    channels = {ch.strings('qcom,glink-channels')[0]: ch for ch in glink.children if 'qcom,glink-channels' in ch.properties}
    assert channels['IPCRTR'].cells('qcom,no-wake-svc') == [400] and 'PMIC_RTR_ADSP_APPS' in channels
    rpc = channels['fastrpcglink-apps-dsp']
    assert rpc.strings('label') == ['adsp'] and rpc.cells('qcom,intents') == [385, 64]
    bank, = (child for child in rpc.children if child.cells('pd-type') == [3])
    handle, sid, mask, other, alias, alias_mask = bank.cells('iommus')
    assert handle == other and handles[handle].scalar('#iommu-cells') == 2
    assert (sid, mask, alias, alias_mask) == (0x1004, 0x80, 0x1044, 0x20)
    assert bank.scalar('reg') == 4 and 'dma-coherent' in bank.properties
    cx, mx = (handles[dsp.scalar(key)].parent for key in ('cx-supply', 'mx-supply'))
    assert (cx.strings('qcom,resource-name'), mx.strings('qcom,resource-name')) == (['lcx.lvl'], ['lmx.lvl'])
    drv = cx.parent
    assert mx.parent is drv and dsp.cells('cx-uV-uA') == dsp.cells('mx-uV-uA')
    drv_name = 'drv-' + str(drv.scalar('qcom,drv-id'))
    rsc = registers(drv.parent)[drv.parent.strings('reg-names').index(drv_name)]
    constants = {'PAGANI_ADSP_TCSR_MUTEX': base + offset + index * stride, 'PAGANI_ADSP_IPCC_SPI': spi,
                 'PAGANI_ADSP_IPCC_BASE': registers(ipcc)[0][0], 'PaganiAdspRemotePid': glink.scalar('qcom,remote-pid'),
                 'PaganiAdspItemSmp2pIn': in_item, 'PaganiAdspItemSmp2pOut': out_item, 'PaganiAdspIpccClientLpass': client,
                 'PaganiAdspSignalGlink': glink_signal, 'PaganiAdspSignalSmp2p': smp_signal,
                 'PaganiAdspRailLevel': dsp.cells('cx-uV-uA')[0], 'PAGANI_ADSP_RSC_DRV2': rsc[0], 'PAGANI_ADSP_RSC_SIZE': rsc[1]}
    for prefix, node in [('REGION', image), ('DTB', dtb), ('SMEM', smem), ('CMD_DB', one('qcom,cmd-db')),
                         ('AOSS', handles[dsp.scalar('qcom,qmp')])]:
        addr, length = registers(node)[0]
        constants['PAGANI_ADSP_' + prefix + ('_BASE' if prefix != 'CMD_DB' else '')] = addr
        constants['PAGANI_ADSP_' + prefix + '_SIZE'] = length

    source = (tree / 'drivers/PaganiAdsp').resolve()
    build = tree / 'build/pagani-adsp'
    report = json.loads((build / 'build-report.json').read_text())
    archive = build / 'libPaganiAdsp.a'
    assert report['darwin24'] and hashlib.sha256(archive.read_bytes()).hexdigest() == report['archive_sha256']
    platform = Path(report['platform'])
    checks = ''.join(f'_Static_assert({name} == {value}, "{name}");\n' for name, value in constants.items())
    subprocess.run(['cc', '-std=c11', '-fsyntax-only', '-I', source, '-I', platform, '-x', 'c', '-'],
                   input='#include "AdspCore.h"\n#include "AdspPlatform.h"\n' + checks, text=True, check=True)
    members = subprocess.check_output(['llvm-ar', 't', archive], text=True).splitlines()
    assert members == report['objects'] and len(members) == 14
    adsp_imports = subprocess.check_output(['llvm-nm', '-ju', archive], text=True).splitlines()
    cpu_exports = subprocess.check_output(['llvm-nm', '-jgU', tree / 'build/armcpu/libArmCpu.a'], text=True).splitlines()
    assert '_armcpu_spi_resolve' in adsp_imports and '_armcpu_spi_resolve' in cpu_exports
    assert '__ZTV28PaganiGicInterruptController' in cpu_exports
    assert '__ZN9IOService22waitForMatchingServiceEP12OSDictionaryy' in adsp_imports
    assert not {'_armcpu_spi_attach', '_armcpu_spi_disable'}.intersection(adsp_imports)
    for folder, key in [(source, 'source_sha256'), (platform, 'platform_sha256')]:
        for name, digest in report[key].items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest

    start = subprocess.check_output(['llvm-objdump', '-dr', '--disassemble-symbols=__ZN13ArmDTPlatform5startEP9IOService',
                                     tree / 'build/armdt-platform/libArmDTPlatform.a'], text=True)
    assert bool(re.search(r'ARM64_RELOC_BRANCH26\s+_pagani_adsp_start$', start, re.M)) == args.linked
    battery = tree / 'build/pagani-battery/libPaganiBattery.a'
    imports = set(subprocess.check_output(['llvm-nm', '-ju', battery], text=True).splitlines())
    assert {n for n in imports if n.startswith('_pagani_adsp_')} == (
        {'_pagani_adsp_channel', '_pagani_adsp_send'} if args.linked else set())
    print(f'PASS: 14 native ADSP objects, {len(constants)} board constants, signed firmware carveouts, '
          f'IPCRTR and PMIC channels; ADSP startup and battery channel {"linked" if args.linked else "off"}')


if __name__ == '__main__':
    main()
