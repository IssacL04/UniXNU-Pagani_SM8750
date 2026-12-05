#!/usr/bin/env python3
"""Check the built-in power source against its built archive and the captured PKX110 FDT."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--dtb', type=Path, required=True)
    parser.add_argument('--linked-adsp', action='store_true', help='expect the native battery manager channel')
    args = parser.parse_args()
    tree = args.tree.resolve()
    sys.path.insert(0, str(tree / 'scripts'))
    from unixnu.devicetree import read_fdt, registers

    root = read_fdt(args.dtb.read_bytes())
    gauge, = (n for n in root.walk() if n.enabled() and 'oplus,batt_nfg8011b' in n.properties
              and 'oplus,bq27541-battery' in n.strings('compatible'))
    bus = gauge.parent
    assert 'qcom,i2c-geni' in bus.strings('compatible')
    (base, size), = registers(bus)
    phandles = {n.scalar('phandle'): n for n in root.walk() if 'phandle' in n.properties}
    default = bus.strings('pinctrl-names').index('default')
    muxes = [n for ref in bus.cells(f'pinctrl-{default}') for n in phandles[ref].walk() if 'function' in n.properties]
    assert sorted((n.strings('function')[0], n.strings('pins')[0]) for n in muxes) == [
        ('i2chub0_se1_l0', 'gpio66'), ('i2chub0_se1_l1', 'gpio67')]
    tlmm, = (n for n in root.walk() if 'qcom,sun-tlmm' in n.strings('compatible') and n.enabled())
    (gpio_base, gpio_size), = registers(tlmm)

    source = tree / 'drivers/PaganiBattery'
    build = tree / 'build/pagani-battery'
    report = json.loads((build / 'build-report.json').read_text())
    assert report['builtin'] and bool(report['adsp_header']) == args.linked_adsp and report['staged_initializer'] is None
    archive = build / 'libPaganiBattery.a'
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == report['archive_sha256']
    for name in ('BatteryI2c.h', 'BatteryGauge.h', 'PaganiBattery.cpp', 'PaganiBatteryService.cpp'):
        assert hashlib.sha256((source / name).read_bytes()).hexdigest() == report['source_sha256'][name]
    subprocess.run(['cc', '-std=c11', '-x', 'c', '-fsyntax-only', '-I', source, '-'], check=True, text=True, input=f'''
#include "BatteryI2c.h"
#include "BatteryGauge.h"
_Static_assert(PGAUGE_ADDRESS == {gauge.scalar('reg')}, "gauge address");
_Static_assert(PBI_SE_BASE == {base} && PBI_SE_SIZE == {size}, "GENI window");
_Static_assert(PBI_TLMM_SDA >= {gpio_base} && PBI_TLMM_SCL + PBI_TLMM_PAGE <= {gpio_base + gpio_size}, "TLMM range");
''')
    service = build / 'obj/PaganiBatteryService.battery.o'
    assert struct.unpack_from('<4I', service.read_bytes()) == (0xfeedfacf, 0x100000c, 0xc0000002, 1)
    imports = set(subprocess.check_output(['llvm-nm', '-ju', service], text=True).splitlines())
    assert {'__ZN15IOPMPowerSource4initEv', '__Z28pagani_battery_start_serviceP9IOService'} <= imports
    print(f'PASS: built-in IOPMPowerSource, NFG8011B at {gauge.scalar("reg"):#x}, '
          f'GENI {base:#x}+{size:#x}, GPIO 66/67')


if __name__ == '__main__':
    main()
