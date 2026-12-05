#!/usr/bin/env python3
"""Build IOStorageFamily-323 for XNU and qualify the UFS base class against the 22H384 donor."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

from kernel_target import TRIPLE, check_object
from iofamily_abi import object_slots, match_donor
from fileset_emit import prelink_info
from kc_image import Image

TREE = Path(__file__).resolve().parents[1]

FAMILY = 'com.apple.iokit.IOStorageFamily'
BASE = 'IOBlockStorageDevice'
BASE_BYTES = 144
REVISION = '1b96f8f04b9dff4dc0277ac43625bf694e62c5aa'


def raw_media_personalities(donor):
    _, metadata = prelink_info(Image(donor))
    bundles = {d['CFBundleIdentifier']: d for d in metadata['_PrelinkInfoDictionary']}
    apfs = bundles['com.apple.filesystems.apfs']
    if FAMILY not in apfs['OSBundleLibraries']:
        raise ValueError('APFS is missing its storage family dependency')
    # IOBlockStorageDevice::init publishes Generic. IOBlockStorageDriver publishes a whole IOMedia
    # with an empty content hint; both 22H384 windows are raw APFS containers.
    block = bundles[FAMILY]['IOKitPersonalities']['IOBlockStorageDriver']
    whole = apfs['IOKitPersonalities']['AppleAPFSContainerSchemeWholeDisk']
    if (block['IOProviderClass'], block['IOClass'], block['IOPropertyMatch']) != (
            BASE, 'IOBlockStorageDriver', {'device-type': 'Generic'}):
        raise ValueError('the donor storage driver does not match the generic block device')
    if (whole['IOProviderClass'], whole['IOClass'], whole['IOPropertyMatch']) != (
            'IOMedia', 'AppleAPFSContainerScheme', [{'Whole': True}]):
        raise ValueError('the donor APFS container scheme does not match whole media')
    return [block['IOClass'], whole['IOClass']]


def build_family(work, source, headers):
    framework = 'BlockStorageDeviceDriverKit'
    xnu = TREE / '.cache/xnu-work'
    include = work / 'include'
    kit = include / framework
    kit.mkdir(parents=True)
    (include / 'DriverKit').symlink_to((xnu / 'iokit/DriverKit').resolve(strict=True))
    (kit / 'IOReturn.h').symlink_to((xnu / 'iokit/IOKit/IOReturn.h').resolve(strict=True))
    sdk = Path(os.environ.get('UNIXNU_SDKROOT') or subprocess.check_output(
        ['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip())
    iig = ([Path(os.environ['XCTOOLCHAIN_PREFIX']) / 'bin/iig']
           if os.environ.get('XCTOOLCHAIN_PREFIX') else ['xcrun', 'iig'])
    generated = work / 'IOUserBlockStorageDevice.iig.cpp'
    xnu_includes = [f'-I{xnu / path}' for path in ('libkern', 'pexpert', 'iokit', 'osfmk', 'bsd', 'EXTERNAL_HEADERS')]
    subprocess.run([*iig, '--def', source / framework / 'IOUserBlockStorageDevice.iig', '--framework-name', framework,
                    '--header', kit / 'IOUserBlockStorageDevice.h', '--impl', generated, '--', '-I', include,
                    *xnu_includes, '-F', TREE / '.cache/fakeroot/System/Library/Frameworks',
                    '-I', sdk / 'usr/include', '-isysroot', sdk, '-x', 'c++', '-std=gnu++2b',
                    '-D__IIG=1', '-DDRIVERKIT_PRIVATE=1', '-DTARGET_OS_DRIVERKIT=1'], check=True)
    record = TREE / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
    record = json.loads(record.read_text().strip().rstrip(','))
    compile_command = runpy.run_path(str(TREE / 'scripts/build-arm-platform.py'))['compile_command']
    layout = work / 'storage-layout.h'
    layout.write_text(f'#include <IOKit/storage/{BASE}.h>\nstatic_assert(sizeof({BASE}) == {BASE_BYTES});\n')
    # At the pinned revision the kext target consists of the root C++ sources and the IIG implementation.
    tracked = subprocess.check_output(['git', '-C', source, 'ls-tree', '--name-only', 'HEAD'], text=True).splitlines()
    sources = [source / name for name in tracked if name.endswith('.cpp')]
    objects = []
    for cpp in [*sources, generated]:
        obj = work / (cpp.stem + '.o')
        cmd = compile_command(record, cpp, obj)
        if cpp.stem == BASE:
            cmd += ['-include', layout]
        subprocess.run([*cmd, '-I', headers / 'include', '-I', source, '-I', include, '-I', kit,
                        '-DTARGET_OS_OSX=0', '-Wno-register', f'-ffile-prefix-map={work}=storage-generated'],
                       cwd=record['directory'], check=True)
        check_object(obj.read_bytes(), obj.name)
        objects.append(obj)
    archive = work / 'libIOStorageFamily.a'
    subprocess.run(['xcrun', 'ar', 'rcs', archive, *objects], env=dict(os.environ, ZERO_AR_DATE='1'), check=True)
    members = subprocess.check_output(['xcrun', 'ar', 't', archive], text=True).splitlines()
    # BSD ar lists its symbol index alongside the object members.
    members = [name for name in members if not name.startswith('__.SYMDEF')]
    if members != [obj.name for obj in objects]:
        raise ValueError('archive members differ from the compiled storage objects')
    return archive, members


def qualify(ufs, obj, donor):
    slots = object_slots(obj, '__ZTV20IOBlockStorageDevice')
    signatures = [s for _, s in slots]
    imports = subprocess.check_output(['xcrun', 'nm', '-ju', ufs], text=True).splitlines()
    base_imports = {s for s in imports if s.startswith(('__ZN20IOBlockStorageDevice',
                                                        '__ZNK20IOBlockStorageDevice',
                                                        '__ZTV20IOBlockStorageDevice'))}
    definitions = set(subprocess.check_output(['xcrun', 'nm', '-jgU', obj], text=True).splitlines())
    if not base_imports or base_imports - definitions:
        raise ValueError(f'{BASE}: incomplete public definitions for driver imports: {sorted(base_imports - definitions)}')
    if len(slots) != 190 or any(s[0] != 1 for s in signatures):
        raise ValueError('expected 190 authenticated slots in the public storage class')
    if [s for _, s in object_slots(ufs, '__ZTV14NativeUfsBlock')][:len(slots)] != signatures:
        raise ValueError('NativeUfsBlock authentication differs from its public base class')
    getter, = [i for i, (name, _) in enumerate(slots) if name == '__ZNK20IOBlockStorageDevice12getMetaClassEv']
    match_donor(donor, signatures, getter, FAMILY, BASE, instance_bytes=BASE_BYTES)
    return dict(driver_object_sha256=hashlib.sha256(ufs.read_bytes()).hexdigest(),
                base_object_sha256=hashlib.sha256(obj.read_bytes()).hexdigest(),
                public_base_imports=sorted(base_imports), base_instance_bytes=BASE_BYTES,
                whole_media_driver_classes=raw_media_personalities(donor),
                authenticated_virtual_slots=len(slots), donor_metaclass=BASE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernelcache', type=Path, required=True)
    args = parser.parse_args()
    if TRIPLE != 'arm64e-apple-ios18.0':
        parser.error('select the 22H384 arm64e profile')
    build = TREE / 'build/native-ufs'
    headers = TREE / 'build/storage-abi'
    if json.loads((headers / 'headers.json').read_text())['source_revision'] != REVISION:
        parser.error('expected prepared IOStorageFamily-323 headers')
    source = TREE / 'refer/IOStorageFamily'
    if subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip() != REVISION:
        parser.error('expected the pinned IOStorageFamily-323 source')
    subprocess.run(['git', '-C', source, 'diff', '--quiet', 'HEAD'], check=True)
    donor = args.kernelcache.read_bytes()
    digest = hashlib.sha256(donor).hexdigest()
    if digest != '557ccde6e0a233594a7328df5177a77c2976e23e4c5dbb6132829bc0ed50fb70':
        parser.error('expected the decompressed n841ap 22H384 kernelcache')
    with tempfile.TemporaryDirectory(dir=build) as folder:
        work = Path(folder)
        archive, members = build_family(work, source, headers)
        obj = work / (BASE + '.o')
        result = qualify(build / 'NativeUfs.o', obj, donor)
        result.update(source_revision=REVISION, kernelcache_sha256=digest, kernel_target=TRIPLE,
                      source_archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                      source_archive_members=members, hardware_tested=False)
        report = work / 'storage-abi.json'
        report.write_text(json.dumps(result, indent=2) + '\n')
        for path in (obj, archive, report):
            path.replace(build / path.name)
    print(f'PASS: {len(members)} storage objects, {result["authenticated_virtual_slots"]} authenticated slots')


if __name__ == '__main__':
    main()
