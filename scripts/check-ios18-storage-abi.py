#!/usr/bin/env python3
"""Compare the compiled UFS vtable with public IOStorageFamily-323 and the 22H384 donor."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import tempfile

from kernel_target import TRIPLE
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernelcache', type=Path, required=True)
    args = parser.parse_args()
    if TRIPLE != 'arm64e-apple-ios18.0':
        parser.error('select the 22H384 arm64e profile')
    build = TREE / 'build/native-ufs'
    report = build / 'storage-abi.json'
    report.unlink(missing_ok=True)
    headers = TREE / 'build/storage-abi'
    if json.loads((headers / 'headers.json').read_text())['source_revision'] != REVISION:
        parser.error('expected prepared IOStorageFamily-323 headers')
    source = TREE / 'refer/IOStorageFamily'
    if subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip() != REVISION:
        parser.error('expected the pinned IOStorageFamily-323 source')
    subprocess.run(['git', '-C', source, 'diff', '--quiet', 'HEAD', '--', BASE + '.cpp'], check=True)
    record = TREE / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
    record = json.loads(record.read_text().strip().rstrip(','))
    compile_command = runpy.run_path(str(TREE / 'scripts/build-arm-platform.py'))['compile_command']
    obj = build / (BASE + '.o')
    cmd = compile_command(record, source / (BASE + '.cpp'), obj)
    with tempfile.TemporaryDirectory(dir=build) as folder:
        layout = Path(folder) / 'storage-layout.h'
        layout.write_text(f'#include <IOKit/storage/{BASE}.h>\nstatic_assert(sizeof({BASE}) == {BASE_BYTES});\n')
        subprocess.run([*cmd, '-I', headers / 'include', '-include', layout], cwd=record['directory'], check=True)
    slots = object_slots(obj, '__ZTV20IOBlockStorageDevice')
    signatures = [s for _, s in slots]
    ufs = build / 'NativeUfs.o'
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
    donor = args.kernelcache.read_bytes()
    digest = hashlib.sha256(donor).hexdigest()
    if digest != '557ccde6e0a233594a7328df5177a77c2976e23e4c5dbb6132829bc0ed50fb70':
        parser.error('expected the decompressed n841ap 22H384 kernelcache')
    match_donor(donor, signatures, getter, FAMILY, BASE, instance_bytes=BASE_BYTES)
    media_drivers = raw_media_personalities(donor)
    report.write_text(json.dumps(dict(source_revision=REVISION, kernelcache_sha256=digest, kernel_target=TRIPLE,
                                      driver_object_sha256=hashlib.sha256(ufs.read_bytes()).hexdigest(),
                                      base_object_sha256=hashlib.sha256(obj.read_bytes()).hexdigest(),
                                      public_base_imports=sorted(base_imports), base_instance_bytes=BASE_BYTES,
                                      whole_media_driver_classes=media_drivers,
                                      authenticated_virtual_slots=len(slots), donor_metaclass=BASE,
                                      hardware_tested=False), indent=2) + '\n')
    print(f'PASS: {len(slots)} authenticated NativeUfsBlock slots match public {BASE} and its 22H384 donor class')


if __name__ == '__main__':
    main()
