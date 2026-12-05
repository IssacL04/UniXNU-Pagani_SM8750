#!/usr/bin/env python3
"""Check the 22H384 haptics archive and the actuator wiring captured on PKX110."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--dtb', type=Path, required=True)
    args = parser.parse_args()
    tree = args.tree.resolve()
    sys.path.insert(0, str(tree / 'scripts'))
    os.environ.update(UNIXNU_XNU_ARCH="arm64e", UNIXNU_IOS_VERSION="18.0")
    from kernel_target import check_object
    from unixnu.devicetree import read_fdt, registers

    root = read_fdt(args.dtb.read_bytes())
    haptics, = (n for n in root.walk() if n.enabled() and 'qcom,hv-haptics' in n.strings('compatible'))
    pmic = haptics.parent
    bus = pmic.parent
    assert 'qcom,spmi-pmic' in pmic.strings('compatible') and 'qcom,spmi-pmic-arb' in bus.strings('compatible')
    windows = dict(zip(bus.strings('reg-names'), registers(bus), strict=True))
    sid, kind = pmic.cells('reg')
    assert kind == 0
    cfg, ptn, hboost = haptics.cells('reg')
    values = {
        'SID': sid, 'PID_CFG': cfg >> 8, 'PID_PTN': ptn >> 8, 'PID_HBST': hboost >> 8,
        'SPMI_CORE': windows['core'][0], 'SPMI_CORE_SZ': windows['core'][1],
        'SPMI_CNFG': windows['cnfg'][0], 'SPMI_CNFG_SZ': windows['cnfg'][1],
        'SPMI_CHNLS': windows['chnls'][0], 'SPMI_OBS': windows['obsrvr'][0], 'SPMI_EE': bus.scalar('qcom,ee'),
        'T_LRA_US': haptics.scalar('qcom,lra-period-us'), 'VMAX_MV': haptics.scalar('qcom,vmax-mv'),
        'FIFO_MV': haptics.scalar('qcom,fifo-vmax-mv'), 'FIFO_THRESH': haptics.scalar('qcom,fifo-empty-threshold'),
        'VBAT_LOW_MV': haptics.scalar('qcom,vbat-low-fifo-vmax-mv'), 'VBAT_LOW_SOC': haptics.scalar('qcom,vbat-low-soc'),
    }
    assert all(addr & 0xff == 0 for addr in (cfg, ptn, hboost))
    assert all(value is not None for value in values.values())
    source = tree / 'drivers/PaganiHaptics'
    constants = ''.join(f'_Static_assert(PAGANI_HAPTICS_{name} == {value}, "{name}");\n'
                        for name, value in values.items())
    subprocess.run(['cc', '-std=c11', '-fsyntax-only', '-I', source, '-I', tree / 'kits/oneplus13t', '-x', 'c', '-'],
                   input='#if __has_include(<PaganiPeripherals.h>)\n#include <PaganiPeripherals.h>\n#endif\n'
                         '#include "PaganiHapticsBoard.h"\n' + constants, text=True, check=True)

    build = tree / 'build/pagani-haptics'
    report = json.loads((build / 'build-report.json').read_text())
    archive = build / 'libPaganiHaptics.a'
    assert report['darwin24'] and hashlib.sha256(archive.read_bytes()).hexdigest() == report['archive_sha256']
    for name, digest in report['source_sha256'].items():
        path = source / ('scripts' if name.endswith('.py') else '') / name
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, name
    members = subprocess.check_output(['llvm-ar', 't', archive], text=True).splitlines()
    assert members == report['objects'] and len(members) == 5
    for member in members:
        check_object(subprocess.check_output(['llvm-ar', 'p', archive, member]), member)
    platform_archive = tree / 'build/armdt-platform/libArmDTPlatform.a'
    start = subprocess.check_output(['llvm-objdump', '-dr', '--disassemble-symbols=__ZN13ArmDTPlatform5startEP9IOService',
                                     platform_archive], text=True)
    assert re.search(r'ARM64_RELOC_BRANCH26\s+_pagani_haptics_start$', start, re.M)
    nm = subprocess.check_output(['llvm-nm', '-m', tree / 'build/pagani-battery/libPaganiBattery.a'], text=True)
    assert re.search(r'\(__DATA,\w+\) external _pagani_battery_status$', nm, re.M)
    print(f"PASS: 5 arm64e members, ArmDTPlatform start, battery provider, SPMI SID {sid}, "
          f"CFG/PTN/HBOOST {cfg:#x}/{ptn:#x}/{hboost:#x}, LRA period {values['T_LRA_US']} us")


if __name__ == '__main__':
    main()
