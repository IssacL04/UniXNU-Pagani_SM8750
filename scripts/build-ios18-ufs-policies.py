#!/usr/bin/env python3
"""Package the two verified 22H384 block policies with the read-only UFS driver."""
import argparse
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import uuid

from kernel_target import TRIPLE, check_object

TREE = Path(__file__).resolve().parents[1]
BUILD = TREE / 'build'
KIT = TREE / 'kits/PaganiVerifiedRoot'


def package(work, archive):
    host = BUILD / 'verified-root-host'
    anchor = runpy.run_path(str(KIT / 'tools/manifest.py'))['public_anchor'](host / 'keys/owner-public.pem')
    view_type = runpy.run_path(str(TREE / 'scripts/prepare-ufs-policies.py'))['View']
    verifier = ctypes.CDLL(str(host / 'verified-root.dylib'))
    verifier.vr_host_open.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint64,
                                      ctypes.POINTER(view_type)]
    lengths = {}
    for name in ('os', 'systemos'):
        policy = BUILD / ('verified-root-' + name)
        proof = json.loads((policy / 'verification.json').read_text())
        envelope = (policy / 'manifest.bin').read_bytes()
        view = view_type()
        if verifier.vr_host_open(envelope, len(envelope), anchor, 1, ctypes.byref(view)):
            raise ValueError(f'{name}: invalid signed block policy')
        digest = os.environ['UNIXNU_ROOT_' + name.upper() + '_SHA256']
        identity = os.environ['UNIXNU_ROOT_' + name.upper() + '_UUID']
        if (bytes(view.volume_uuid) != uuid.UUID(identity).bytes or bytes(view.image_sha256).hex() != digest
                or proof['image_sha256'] != digest or proof['kernel_target'] != TRIPLE
                or not proof['real_c_signature_and_block_verification'] or proof['blocks_verified'] != view.block_count
                or hashlib.sha256(envelope).hexdigest() != proof['manifest_sha256']):
            raise ValueError(f'{name}: signed policy and complete readback must match the selected donor')
        (work / (name + '.bin')).write_bytes(envelope)
        lengths[name] = len(envelope)
    (work / 'key.bin').write_bytes(anchor)

    recipe = TREE / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
    record = json.loads(recipe.read_text().strip().rstrip(','))
    data = ['.section __DATA_CONST,__const']
    for name, symbol in [('key', 'verified_root_key'), ('os', 'pagani_os_policy'), ('systemos', 'pagani_systemos_policy')]:
        data.extend(['.balign 8', f'.globl _{symbol}', f'_{symbol}:', f'.incbin "{name}.bin"'])
    (work / 'policy_data.S').write_text('\n'.join(data) + '\n')
    subprocess.run([record['arguments'][0], '-target', TRIPLE, '-mkernel', '-c', 'policy_data.S', '-o', 'policy_data.o'],
                   cwd=work, check=True)
    # Let the kernel C++ compiler emit the pointer relocations for the driver's exact declaration.
    table = ['#include "VerifiedBlockPolicy.h"']
    for name, length in lengths.items():
        table.append(f'extern "C" const uint8_t pagani_{name}_policy[{length}];')
    table.append('const NativeVerifiedBlockPolicy verified_root_policies[] = {')
    table.extend(f'    {{ pagani_{name}_policy, sizeof(pagani_{name}_policy) }},' for name in lengths)
    table += ['};', 'const uint64_t verified_root_policy_count = sizeof(verified_root_policies) / sizeof(verified_root_policies[0]);']
    source = work / 'policy_index.cpp'
    source.write_text('\n'.join(table) + '\n')
    compile_command = runpy.run_path(str(TREE / 'scripts/build-arm-platform.py'))['compile_command']
    cmd = compile_command(record, source, work / 'policy_index.o')
    subprocess.run([*cmd, '-g0', '-I', KIT / 'include'], cwd=record['directory'], check=True)
    objects = [work / name for name in ('policy_data.o', 'policy_index.o')]
    for obj in objects:
        check_object(obj.read_bytes(), obj.name)
    methods = archive.parent / 'PaganiBlockStorageMethods.o'
    abi = json.loads((archive.parent / 'storage-abi.json').read_text())
    if (abi['storage_class_owner'] != 'com.apple.iokit.IOStorageFamily' or
            hashlib.sha256(methods.read_bytes()).hexdigest() != abi['linked_base_sha256'] or
            hashlib.sha256((archive.parent / 'NativeUfs.o').read_bytes()).hexdigest() != abi['driver_object_sha256']):
        raise ValueError('compiled storage objects differ from the qualified donor ABI')
    objects.append(methods)
    candidate = work / archive.name
    shutil.copyfile(archive.with_name('libNativeUfs.a'), candidate)
    subprocess.run(['xcrun', 'ar', 'rcs', candidate, *objects], check=True)
    packed = subprocess.check_output(['xcrun', 'ar', 'p', candidate, 'NativeUfs.o'])
    if hashlib.sha256(packed).hexdigest() != abi['driver_object_sha256']:
        raise ValueError('packaged UFS driver differs from the qualified object')
    candidate.replace(archive)
    print(f'{archive}: both donor policies verified, {sum(lengths.values())} signed bytes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--when-enabled', action='store_true', help='only build when XNU_NATIVE_UFS=1')
    args = parser.parse_args()
    if args.when_enabled and os.environ.get('XNU_NATIVE_UFS') != '1':
        raise SystemExit(0)
    if TRIPLE != 'arm64e-apple-ios18.0' or os.environ.get('UNIXNU_IPSW_BUILD') != '22H384':
        parser.error('select the 22H384 kernel and donor profile')
    if os.environ.get('XNU_NATIVE_UFS_FAMILY_ARCHIVE'):
        parser.error('22H384 uses the fileset storage family. Reapply oneplus13t_ios18_defconfig to remove the native family archive.')
    archive = BUILD / 'native-ufs/libPaganiUfsRoot.a'
    with (BUILD / 'verified-root.lock').open('a') as lock, tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        fcntl.flock(lock, fcntl.LOCK_SH)
        package(Path(tmp), archive)
