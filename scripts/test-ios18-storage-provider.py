#!/usr/bin/env python3
"""Exercise 22H384 UFS class loading and check the provider in the actual root archive."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib

DEVICE = Path(__file__).resolve().parents[1]
FAMILY = 'com.apple.iokit.IOStorageFamily'
APFS = 'com.apple.filesystems.apfs'


class ArchiveDefinitions:
    """The emitter consumes section-defined names. These inputs are unlinked archive members."""
    def __init__(self, path):
        self.path = path

    def symbols(self):
        definitions = {}
        listing = subprocess.check_output(['llvm-nm', '-U', self.path], text=True)
        for address, name in re.findall(r'^([0-9a-fA-F]+) [A-Za-z] (\S+)$', listing, re.M):
            definitions.setdefault(int(address, 16), []).append(name)
        if not definitions:
            raise ValueError(f'{self.path} has no defined symbols')
        return definitions


def host_registration(tree, temp):
    xnu = tree / '.cache/xnu-work/libkern/c++'
    loader = (xnu / 'OSKext.cpp').read_text()
    metadata = (xnu / 'OSMetaClass.cpp').read_text()
    driver = (tree / 'drivers/NativeUfs/NativeUfs.cpp').read_text()
    fixture = (DEVICE / 'scripts/fixtures/ios18-storage-provider.cpp').read_text()
    methods = []
    for name in ('OSMetaClassBase::safeMetaCast', 'OSMetaClassBase::metaCast', 'OSMetaClass::checkMetaCast'):
        match = re.search(r'^OSMetaClassBase \*\n' + name + r'\([^;{]*?\)(?: const)?\n\{.*?^\}',
                          metadata, re.M | re.S)
        if not match:
            raise ValueError(f'XNU is missing {name}')
        methods.append(match.group())
    pre = re.search(r'^void \*\nOSMetaClass::preModLoad\(.*?^\}', metadata, re.M | re.S)
    if not pre:
        raise ValueError('selected XNU lacks the metaclass loader transaction')
    fixture = fixture.replace('/* XNU CAST ROUTINES */', '\n'.join([*methods, pre.group()]))
    start = loader.index('extern "C" const OSMetaClass *\npagani_ufs_register_block_class(')
    fixture = fixture.replace('/* XNU STORAGE REGISTRATION */', loader[start:loader.index('\n}', start) + 2])
    start = driver.index('extern "C" const OSMetaClass *pagani_ufs_register_block_class')
    fixture = fixture.replace('/* PAGANI WINDOW REGISTRATION */', driver[start:driver.index('\n#else', start)])
    cpp = temp / 'storage.cpp'
    cpp.write_text(fixture)
    exe = temp / 'registration'
    subprocess.run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all', '-pthread', cpp, '-o', exe], check=True)
    for mode in ('normal', 'retry', 'fail-commit'):
        subprocess.run([exe, mode], timeout=15, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--kernelcache', type=Path, required=True)
    args = parser.parse_args()
    tree = args.tree.resolve()
    sys.path.insert(0, str(tree / 'kits/XnuPrelink'))
    from fileset_emit import check_storage_provider, dependency_closure, prelink_info, rebase_collection
    from kc_image import Image
    profile = tomllib.loads((DEVICE / 'board.toml').read_text())['os_overrides']['ios-18.7.11-22H384']['kernel']['prelink']
    data = args.kernelcache.read_bytes()
    assert hashlib.sha256(data).hexdigest() == profile['kernelcache_sha256']
    image = Image(data)
    _, info = prelink_info(image)
    entries = {e['CFBundleIdentifier']: e for e in info['_PrelinkInfoDictionary']}
    assert {APFS, FAMILY} <= set(profile['roots']) and FAMILY in entries[APFS]['OSBundleLibraries']
    roots = set(profile['roots'])
    closure = dependency_closure(image, roots)
    identifier, address = profile['early_security_init'].split('=')
    collection, _, _ = rebase_collection(image, image.base, closure, {identifier: int(address, 0)}, roots)
    retained = {e['CFBundleIdentifier']: e for e in prelink_info(collection)[1]['_PrelinkInfoDictionary']}
    for bundle, names in ((FAMILY, ('IOBlockStorageDriver', 'IOMediaBSDClient')),
                          (APFS, ('AppleAPFSContainerSchemeWholeDisk', 'AppleAPFSVolumeBSDClient'))):
        matching = retained[bundle]['IOKitPersonalities']
        assert set(names) <= matching.keys() and matching == entries[bundle]['IOKitPersonalities']
    assert FAMILY in retained[APFS]['OSBundleLibraries']
    build = tree / 'build/native-ufs'
    root = build / 'libPaganiUfsRoot.a'
    report = json.loads((build / 'storage-abi.json').read_text())
    members = subprocess.check_output(['llvm-ar', 't', root], text=True).splitlines()
    assert report['storage_class_owner'] == FAMILY and len(members) == len(set(members))
    for name in members:
        obj = subprocess.check_output(['llvm-ar', 'p', root, name])
        if name in ('NativeUfs.o', 'PaganiBlockStorageMethods.o'):
            key = 'driver_object_sha256' if name == 'NativeUfs.o' else 'linked_base_sha256'
            assert hashlib.sha256(obj).hexdigest() == report[key]
    assert {'NativeUfs.o', 'PaganiBlockStorageMethods.o', 'policy_data.o', 'policy_index.o'} <= set(members)
    check_storage_provider(ArchiveDefinitions(root), closure)
    try:
        check_storage_provider(ArchiveDefinitions(build / 'IOBlockStorageDevice.o'), closure)
    except ValueError as exc:
        assert 'IOBlockStorageDevice' in str(exc)
    else:
        raise AssertionError('the reference family unexpectedly passed the duplicate-class guard')
    with tempfile.TemporaryDirectory() as folder:
        host_registration(tree, Path(folder))
    print('PASS: root archive and donor APFS have one storage class owner; the public reference is rejected as a second owner')
    print('PASS: the fileset metadata filter retains the donor block, BSD, whole-container and APFS volume matches')
    print('PASS: native UFS allocation and Darwin casts, eight callers, recursive load, dependency retry and partial failure')


if __name__ == '__main__':
    main()
