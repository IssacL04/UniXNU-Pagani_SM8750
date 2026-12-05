#!/usr/bin/env python3
"""Compile the physical button service and qualify its HID ABI and reports for 22H384."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

from iofamily_abi import match_donor, object_slots
from fileset_emit import prelink_info
from kc_image import Image
from kernel_target import TRIPLE

TREE = Path(__file__).resolve().parents[1]
FIXTURES = TREE / 'scripts/fixtures'
HID_REV = 'e31e90a24c27ad6cbe981650d12a1a4124065b03'
GRAPHICS_REV = '4d3fd008c80d1414c9da8f02ea67d534b47158c2'
DONOR_SHA256 = '557ccde6e0a233594a7328df5177a77c2976e23e4c5dbb6132829bc0ed50fb70'
HID_BASE_BYTES = 208


def pinned_source(name, revision):
    source = TREE / 'refer' / name
    head = subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip()
    if head != revision:
        raise ValueError(f'{name}: expected {revision}, found {head}')
    subprocess.run(['git', '-C', source, 'diff', '--quiet', 'HEAD'], check=True)
    return source


def compile_buttons(work, hid, graphics, inputs, device):
    xnu = TREE / '.cache/xnu-work'
    include = work / 'include'
    for name, path in {
        'IOKit/hid': hid / 'IOHIDFamily',
        'IOKit/hidsystem': hid / 'IOHIDSystem/IOKit/hidsystem',
        'IOKit/graphics': graphics / 'IOGraphicsFamily/IOKit/graphics',
        'DriverKit': xnu / 'iokit/DriverKit',
        'HIDDriverKit/IOHIDDeviceTypes.h': hid / 'IOHIDFamily/IOHIDDeviceTypes.h',
    }.items():
        dest = include / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.symlink_to(path.resolve(strict=True))

    # Read the published scalar types before IIG gives KERNEL its interface-annotation meaning.
    types = work / 'iig-types.h'
    types.write_text('#define KERNEL 0\n#include <HIDDriverKit/IOHIDDeviceTypes.h>\n#undef KERNEL\n')
    sdk = os.environ.get('UNIXNU_SDKROOT')
    if not sdk:
        sdk = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
    sdk = Path(sdk)
    iig = ([Path(os.environ['XCTOOLCHAIN_PREFIX']) / 'bin/iig']
           if os.environ.get('XCTOOLCHAIN_PREFIX') else ['xcrun', 'iig'])
    xnu_headers = [xnu / folder for folder in ('libkern', 'pexpert', 'iokit', 'osfmk', 'bsd', 'EXTERNAL_HEADERS')]
    subprocess.run([*iig, '--def', hid / 'HIDDriverKit/IOHIDDevice.iig', '--framework-name', 'HIDDriverKit',
                    '--header', include / 'HIDDriverKit/IOHIDDevice.h', '--impl', work / 'IOHIDDevice.iig.cpp',
                    '--', '-include', types, '-I', include, *[f'-I{path}' for path in xnu_headers],
                    '-F', TREE / '.cache/fakeroot/System/Library/Frameworks', '-I', sdk / 'usr/include',
                    '-isysroot', sdk, '-x', 'c++', '-std=gnu++2b', '-D__IIG=1',
                    '-DDRIVERKIT_PRIVATE=1', '-DTARGET_OS_DRIVERKIT=1'], check=True)
    record = TREE / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
    record = json.loads(record.read_text().strip().rstrip(','))
    compile_command = runpy.run_path(str(TREE / 'scripts/build-arm-platform.py'))['compile_command']
    for source in (inputs / 'PaganiButtons.cpp', FIXTURES / 'pagani-hid-abi.cpp'):
        cmd = compile_command(record, source, work / (source.stem + '.o'))
        subprocess.run([*cmd, '-I', include, '-I', inputs, '-I', TREE / 'kits/Sm8750Platform',
                        '-I', device / 'package', '-idirafter', sdk / 'usr/include',
                        f'-fdebug-prefix-map={work}=pagani-hid-generated', f'-DPAGANI_DONOR_HID_BYTES={HID_BASE_BYTES}'],
                       cwd=record['directory'], check=True)
    return work / 'PaganiButtons.o'


def check_reports(work, hid, device, inputs):
    system = hid / 'IOHIDSystem'
    binary = work / 'hid-reports'
    # The archive build puts Darwin as/ld first on PATH even on Linux. Use the host toolchain throughout.
    host_env = dict(os.environ, PATH=os.defpath)
    host_env.pop('SDKROOT', None)
    host_env.pop('CCC_OVERRIDE_OPTIONS', None)
    # RTKIT selects the parser's portable scalar types. Its userspace allocator uses calloc/free.
    subprocess.run(['/usr/bin/cc', '-std=gnu11', '-Wno-multichar', '-DRTKIT=1', '-D__unused=__attribute__((unused))',
                    '-include', 'string.h', '-I', hid / 'IOHIDFamily', '-I', system / 'IOKit/hidsystem',
                    '-I', inputs, '-I', device / 'package', *sorted((system / 'IOHIDDescriptorParser').glob('*.c')),
                    inputs / 'S3910.c', FIXTURES / 'pagani-hid-reports.c', '-o', binary], env=host_env, check=True)
    subprocess.run([binary], check=True)


def check_button_wiring(dtb, device):
    from unixnu.devicetree import read_fdt, registers
    root = read_fdt(dtb.read_bytes())
    nodes = list(root.walk())
    keys = {n.scalar('linux,code'): n for n in nodes if n.enabled() and 'linux,code' in n.properties}
    power, volume_up, volume_down, plus = (keys[code] for code in (116, 115, 114, 735))
    power_irq = power.cells('interrupts')
    up_irq = volume_up.cells('interrupts')
    if volume_up.parent is not power.parent or power_irq[:2] != up_irq[:2]:
        raise ValueError('power and volume-up must share the PON peripheral')
    handles = {n.scalar('phandle'): n for n in nodes if 'phandle' in n.properties}
    gpio_handle, pin, polarity = volume_down.cells('gpios')
    plus_handle, plus_pin, plus_polarity = plus.cells('gpios')
    bank, tlmm = handles[gpio_handle], handles[plus_handle]
    if ('qcom,pm8550-gpio' not in bank.strings('compatible') or 'qcom,sun-tlmm' not in tlmm.strings('compatible')
            or polarity != 1 or plus_polarity != 1):
        raise ValueError('expected active-low PM8550 and TLMM button inputs')
    controller = bank.parent.parent
    if controller is not power.parent.parent.parent:
        raise ValueError('button PMICs must share the SPMI arbiter')
    regions = dict(zip(controller.strings('reg-names'), registers(controller), strict=True))
    gpio_ppid = (bank.parent.cells('reg')[0] << 8) | ((bank.cells('reg')[0] >> 8) + pin - 1)
    checks = {
        'PAGANI_SPMI_CORE': regions['core'][0], 'PAGANI_SPMI_CNFG': regions['cnfg'][0],
        'PAGANI_SPMI_OBS': regions['obsrvr'][0], 'PAGANI_SPMI_EE': controller.scalar('qcom,ee'),
        'PAGANI_PON_PPID': power_irq[0] << 8 | power_irq[1], 'PAGANI_GPIO_PPID': gpio_ppid,
        'PAGANI_PON_POWER': 1 << power_irq[2], 'PAGANI_PON_VOLUME_UP': 1 << up_irq[2],
        'PAGANI_PLUS_KEY_GPIO': plus_pin,
    }
    code = '#include "PaganiPeripherals.h"\n' + ''.join(
        f'_Static_assert({key} == {value}, "{key}");\n' for key, value in checks.items())
    subprocess.run(['/usr/bin/cc', '-std=c11', '-fsyntax-only', '-x', 'c', '-I', device / 'package', '-'],
                   input=code, text=True, check=True)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernelcache', type=Path, required=True)
    parser.add_argument('--dtb', type=Path, help='also check physical button wiring against the captured PKX110 FDT')
    parser.add_argument('--device', type=Path, default=os.environ.get('UNIXNU_DEVICE'),
                        required='UNIXNU_DEVICE' not in os.environ)
    args = parser.parse_args()
    if TRIPLE != 'arm64e-apple-ios18.0':
        parser.error('select the 22H384 arm64e profile')
    build = TREE / 'build/hid-abi'
    build.mkdir(parents=True, exist_ok=True)
    report = build / 'hid-abi.json'
    report.unlink(missing_ok=True)
    donor = args.kernelcache.read_bytes()
    if hashlib.sha256(donor).hexdigest() != DONOR_SHA256:
        parser.error('expected the decompressed n841ap 22H384 kernelcache')
    device = args.device.resolve()
    inputs = TREE / 'drivers/PaganiInput'
    hid = pinned_source('IOHIDFamily', HID_REV)
    graphics = pinned_source('IOGraphics', GRAPHICS_REV)
    with tempfile.TemporaryDirectory(dir=build) as folder:
        work = Path(folder)
        obj = compile_buttons(work, hid, graphics, inputs, device)
        slots = object_slots(obj, '__ZTV13PaganiButtons')
        probe = object_slots(work / 'pagani-hid-abi.o', '__ZTV17PaganiHidAbiProbe')
        if (len(slots) != 207 or any(sig[0] != 1 for _, sig in slots)
                or [sig for _, sig in slots] != [sig for _, sig in probe]):
            raise ValueError('expected 207 authenticated IOHIDDevice slots')
        getter, = [i for i, (name, _) in enumerate(slots) if name == '__ZNK13PaganiButtons12getMetaClassEv']
        match_donor(donor, [sig for _, sig in slots], getter, 'com.apple.iokit.IOHIDFamily', 'IOHIDDevice',
                    instance_bytes=HID_BASE_BYTES)
        _, metadata = prelink_info(Image(donor))
        driver, = (d for d in metadata['_PrelinkInfoDictionary'] if d['CFBundleIdentifier'] == 'com.apple.iokit.IOHIDEventDriver')
        keyboard = driver['IOKitPersonalities']['HID Keyboard Driver']
        if (keyboard['IOProviderClass'] != 'IOHIDInterface' or keyboard['IOClass'] != 'IOHIDEventDriver' or
                {'DeviceUsagePage': 1, 'DeviceUsage': 6} not in keyboard['DeviceUsagePairs'] or
                keyboard['HIDDefaultBehavior'] != ''):
            raise ValueError('donor keyboard personality does not match the physical key descriptor')
        check_reports(work, hid, device, inputs)
        archive = work / 'libPaganiButtons.a'
        subprocess.run(['xcrun', 'ar', 'rcs', archive, obj], check=True, env=dict(os.environ, ZERO_AR_DATE='1'))
        output = TREE / 'build/pagani-input'
        output.mkdir(exist_ok=True)
        result = dict(hid_revision=HID_REV, graphics_revision=GRAPHICS_REV, kernelcache_sha256=DONOR_SHA256,
                      kernel_target=TRIPLE, authenticated_virtual_slots=len(slots),
                      buttons_class='PaganiButtons', base_instance_bytes=HID_BASE_BYTES, event_driver=keyboard['IOClass'],
                      buttons_archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                      touch_contacts=10, touch_report_bytes=62, buttons_report_bytes=2,
                      hardware_tested=False)
        if args.dtb:
            result['button_wiring'] = check_button_wiring(args.dtb, device)
        temp_report = work / 'hid-abi.json'
        temp_report.write_text(json.dumps(result, indent=2) + '\n')
        archive.replace(output / archive.name)
        temp_report.replace(report)
    print('PASS: PaganiButtons archive, 207 authenticated slots, donor keyboard match and physical reports')


if __name__ == '__main__':
    main()
