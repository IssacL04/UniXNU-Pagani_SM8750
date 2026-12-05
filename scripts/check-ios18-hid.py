#!/usr/bin/env python3
"""Check the physical report transport against Darwin 24 headers, the donor and Apple's HID parser."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

from iofamily_abi import match_donor, object_slots
from kernel_target import TRIPLE

TREE = Path(__file__).resolve().parents[1]
FIXTURES = TREE / 'scripts/fixtures'
HID_REV = 'e31e90a24c27ad6cbe981650d12a1a4124065b03'
GRAPHICS_REV = '4d3fd008c80d1414c9da8f02ea67d534b47158c2'
DONOR_SHA256 = '557ccde6e0a233594a7328df5177a77c2976e23e4c5dbb6132829bc0ed50fb70'


def pinned_source(name, revision):
    source = TREE / 'refer' / name
    head = subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip()
    if head != revision:
        raise ValueError(f'{name}: expected {revision}, found {head}')
    subprocess.run(['git', '-C', source, 'diff', '--quiet', 'HEAD'], check=True)
    return source


def compile_transport(work, hid, graphics, inputs):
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
    obj = work / 'pagani-hid-abi.o'
    cmd = compile_command(record, FIXTURES / 'pagani-hid-abi.cpp', obj)
    subprocess.run([*cmd, '-I', include, '-I', inputs, '-idirafter', sdk / 'usr/include'],
                   cwd=record['directory'], check=True)
    return obj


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernelcache', type=Path, required=True)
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
    inputs = device / 'drivers/PaganiInput'
    hid = pinned_source('IOHIDFamily', HID_REV)
    graphics = pinned_source('IOGraphics', GRAPHICS_REV)
    with tempfile.TemporaryDirectory(dir=build) as folder:
        work = Path(folder)
        obj = compile_transport(work, hid, graphics, inputs)
        slots = object_slots(obj, '__ZTV17PaganiHidAbiProbe')
        if len(slots) != 207 or any(sig[0] != 1 for _, sig in slots):
            raise ValueError('expected 207 authenticated IOHIDDevice slots')
        getter, = [i for i, (name, _) in enumerate(slots) if name == '__ZNK11IOHIDDevice12getMetaClassEv']
        match_donor(donor, [sig for _, sig in slots], getter, 'com.apple.iokit.IOHIDFamily', 'IOHIDDevice')
        check_reports(work, hid, device, inputs)
        result = dict(hid_revision=HID_REV, graphics_revision=GRAPHICS_REV, kernelcache_sha256=DONOR_SHA256,
                      kernel_target=TRIPLE, authenticated_virtual_slots=len(slots),
                      touch_contacts=10, touch_report_bytes=62, buttons_report_bytes=2,
                      hardware_tested=False)
        temp_report = work / 'hid-abi.json'
        temp_report.write_text(json.dumps(result, indent=2) + '\n')
        temp_report.replace(report)
    print('PASS: 207 public IOHIDDevice slots match 22H384; Apple parser decoded ten contacts, lifts and physical keys')


if __name__ == '__main__':
    main()
