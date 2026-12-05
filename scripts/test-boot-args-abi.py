#!/usr/bin/env python3
"""Check the firmware handoff against the selected XNU platform expert's compiler record."""
import argparse
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile


FIELDS = [
    ('Revision', 'Revision'), ('Version', 'Version'), ('VirtualBase', 'virtBase'),
    ('PhysicalBase', 'physBase'), ('MemorySize', 'memSize'), ('TopOfKernelData', 'topOfKernelData'),
    ('Video[0]', 'Video.v_baseAddr'), ('Video[1]', 'Video.v_display'), ('Video[2]', 'Video.v_rowBytes'),
    ('Video[3]', 'Video.v_width'), ('Video[4]', 'Video.v_height'), ('Video[5]', 'Video.v_depth'),
    ('MachineType', 'machineType'), ('DeviceTree', 'deviceTreeP'), ('DeviceTreeLength', 'deviceTreeLength'),
    ('CommandLine', 'CommandLine'), ('BootFlags', 'bootFlags'), ('MemorySizeActual', 'memSizeActual'),
]


def layout(structure, fields):
    values = [f'sizeof({structure})', f'_Alignof({structure})']
    for field in fields:
        values.extend([f'__builtin_offsetof({structure}, {field})', f'sizeof((({structure} *)0)->{field})'])
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True, help='assembled UniXNU build tree')
    parser.add_argument('--uefi', type=Path, required=True, help='Pagani UEFI source with Mu_Basecore')
    args = parser.parse_args()
    tree = args.tree.resolve()
    headers = args.uefi.resolve() / 'Mu_Basecore/MdePkg/Include'
    driver = tree / 'drivers/PaganiDarwinBoot/DarwinBootPkg/Driver'
    firmware, kernel = zip(*FIELDS)
    expressions = layout('DARWIN_BOOT_ARGS', firmware)
    source = '#include "BootArgs.h"\nconst unsigned boot_layout[] = {' + ', '.join(expressions) + '};'
    ir = subprocess.check_output(['clang', '-target', 'aarch64-unknown-windows-msvc', '-ffreestanding',
                                  '-fshort-wchar', '-I', headers, '-I', headers / 'AArch64', '-I', driver,
                                  '-x', 'c', '-S', '-emit-llvm', '-o', '-', '-'], text=True, input=source)
    array = next(line for line in ir.splitlines() if line.startswith('@boot_layout = '))
    values = re.findall(r'\bi32 (\d+)\b', array)
    checks = ['#include <sys/types.h>', '#include <pexpert/boot.h>']
    for expr, value in zip(layout('boot_args', kernel), values, strict=True):
        checks.append(f'_Static_assert({expr} == {value}, "{expr} differs from the firmware ABI");')

    sys.path.insert(0, str(tree / 'scripts'))
    compile_command = runpy.run_path(str(tree / 'scripts/build-arm-platform.py'))['compile_command']
    recipe = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/pexpert/DEVELOPMENT/pe_init.o.json'
    record = json.loads(recipe.read_text().strip().rstrip(','))
    with tempfile.TemporaryDirectory() as scratch:
        probe = Path(scratch) / 'boot_handoff.c'
        probe.write_text('\n'.join(checks) + '\n')
        command = compile_command(record, probe, probe.with_suffix('.o'))
        subprocess.run(command, cwd=record['directory'], check=True)
    print(f'PASS: {values[0]}-byte boot_args, alignment {values[1]}, offsets and widths of all {len(FIELDS)} fields')


if __name__ == '__main__':
    main()
