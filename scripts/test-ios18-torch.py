#!/usr/bin/env python3
"""Check the 22H384 kernel flashlight path against the captured PKX110 device tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile


def board_wiring(root, source, package):
    from unixnu.devicetree import registers

    flash, = (n for n in root.walk() if n.enabled() and 'qcom,qti-pm8350c-flash-led' in n.strings('compatible'))
    pmic = flash.parent
    bus = pmic.parent
    assert 'qcom,spmi-pmic' in pmic.strings('compatible') and 'qcom,spmi-pmic-arb' in bus.strings('compatible')
    sid, kind = pmic.cells('reg')
    base = flash.scalar('reg')
    assert kind == 0 and base & 255 == 0
    windows = dict(zip(bus.strings('reg-names'), registers(bus), strict=True))
    torches = {n.scalar('phandle'): n for n in flash.children if n.enabled() and n.strings('label') == ['torch']}
    cameras = [n for n in root.walk() if n.enabled() and 'qcom,camera-flash' in n.strings('compatible') and 'torch-source' in n.properties]
    handles, = {tuple(n.cells('torch-source')) for n in cameras}
    channels = [torches[h].scalar('qcom,id') for h in handles]
    assert sorted(channels) == [0, 1]
    currents = [torches[h].scalar('qcom,max-current-ma') for h in handles]
    assert min(currents) == 500
    cap, _ = flash.cells('qcom,thermal-derate-current')
    values = dict(SID=sid, PID=base >> 8, CHANNELS=sum(1 << c for c in channels),
                  SPMI_CORE=windows['core'][0], SPMI_CORE_SZ=windows['core'][1],
                  SPMI_CNFG=windows['cnfg'][0], SPMI_CNFG_SZ=windows['cnfg'][1],
                  SPMI_OBS=windows['obsrvr'][0], SPMI_CHNLS=windows['chnls'][0], SPMI_EE=bus.scalar('qcom,ee'))
    checks = ['#include "PaganiPeripherals.h"', '#include "PaganiTorchBoard.h"', '#include "TorchCore.h"']
    checks += [f'_Static_assert(PAGANI_TORCH_{name} == {value}, "{name}");' for name, value in values.items()]
    checks += [f'_Static_assert(PAGANI_TORCH_HARD_MA <= {min(cap, *currents)}, "board current cap");',
               '_Static_assert(PGT_DEFAULT_MA == 50 && PGT_DEFAULT_MA <= PAGANI_TORCH_HARD_MA, "default current");']
    subprocess.run(['cc', '-std=c11', '-fsyntax-only', '-I', source, '-I', package, '-x', 'c', '-'],
                   input='\n'.join(checks), text=True, check=True)
    print(f'PASS: PM8550 SID {sid}, base {base:#x}, torch channels {channels}, {len(cameras)} camera routes, cap {cap} mA')


def sysctl_control(obj):
    from iofamily_abi import object_symbol

    raw, addr, (base, _, fileoff, _, reloff, count), names = object_symbol(obj, '_sysctl__kern_pagani_torch')
    number, kind = struct.unpack_from('<iI', raw, fileoff + addr - base + 16)
    assert number == -1 and kind & 0xf == 2  # OID_AUTO, CTLTYPE_INT
    assert (kind & 0xd0000000) == 0xc0000000  # RD | WR, without ANYBODY
    authenticated = {}
    for offset, reloc in struct.iter_unpack('<II', raw[reloff:reloff + 8 * count]):
        if reloc >> 28 == 11 and (reloc >> 25) & 7 == 7:  # external 64-bit authenticated pointer
            word, = struct.unpack_from('<Q', raw, fileoff + offset)
            assert word >> 63
            authenticated[base + offset - addr] = (names[reloc & 0xffffff], word >> 49 & 3)
    assert authenticated[0] == ('_sysctl__kern_children', 2)  # DA
    assert authenticated[48] == ('_sysctl_pagani_torch', 0)  # IA
    print('PASS: authenticated kern parent and level handler, root-only integer writes')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', required=True, type=Path)
    parser.add_argument('--dtb', required=True, type=Path)
    args = parser.parse_args()
    tree = args.tree.resolve()
    sys.path.insert(0, str(tree / 'scripts'))
    os.environ.update(UNIXNU_XNU_ARCH='arm64e', UNIXNU_IOS_VERSION='18.0')
    from kernel_target import check_object
    from unixnu.devicetree import read_fdt

    source = tree / 'drivers/PaganiTorch'
    board_wiring(read_fdt(args.dtb.read_bytes()), source, tree / 'kits/oneplus13t')
    build = tree / 'build/pagani-torch'
    report = json.loads((build / 'build-report.json').read_text())
    archive = build / 'libPaganiTorch.a'
    assert report['darwin24'] and hashlib.sha256(archive.read_bytes()).hexdigest() == report['archive_sha256']
    for name, digest in report['source_sha256'].items():
        path = source / ('scripts' if name.endswith('.py') else '') / name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
    members = subprocess.check_output(['llvm-ar', 't', archive], text=True).splitlines()
    assert members == report['objects'] and set(members) == {
        'TorchSpmi.torch.o', 'TorchCore.torch.o', 'PaganiTorchSysctl.torch.o', 'PaganiTorch.torch.o'}
    with tempfile.TemporaryDirectory() as tmp:
        for name in members:
            data = subprocess.check_output(['llvm-ar', 'p', archive, name])
            check_object(data, name)
            if name == 'PaganiTorchSysctl.torch.o':
                obj = Path(tmp) / name
                obj.write_bytes(data)
                sysctl_control(obj)
    platform = tree / 'build/armdt-platform/libArmDTPlatform.a'
    start = subprocess.check_output(['llvm-objdump', '-dr', '--disassemble-symbols=__ZN13ArmDTPlatform5startEP9IOService',
                                     platform], text=True)
    assert re.search(r'ARM64_RELOC_BRANCH26\s+_pagani_torch_start$', start, re.M)
    print('PASS: four arm64e kernel ABI v0 objects and direct ArmDTPlatform start call')


if __name__ == '__main__':
    main()
