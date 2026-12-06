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
import struct
import subprocess
import tempfile
import uuid

from kernel_target import KERNEL_CONFIG, OBJ_SUBDIR, TRIPLE, check_object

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
    manifests = []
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
        manifests.append(envelope)
        lengths[name] = len(envelope)
    (work / 'key.bin').write_bytes(anchor)

    # Package the signed policies in a VROOTB01 sidecar so the large hash tables
    # live outside the coalesced __DATA_CONST fileset hole.
    cursor = 32 + 16 * len(manifests)
    table = bytearray()
    for blob in manifests:
        table += struct.pack('<QQ', cursor, len(blob))
        cursor += len(blob)
    bundle = struct.pack('<8sQQQ', b'VROOTB01', 1, len(manifests), cursor) + table + b''.join(manifests)
    bundle_tmp = work / 'root-policies.bin'
    bundle_tmp.write_bytes(bundle)
    bundle_tmp.replace(archive.parent / 'root-policies.bin')

    recipe = TREE / 'build/xnu/ios-obj' / OBJ_SUBDIR / 'iokit' / KERNEL_CONFIG / 'IOPlatformExpert.cpo.json'
    record = json.loads(recipe.read_text().strip().rstrip(','))
    data = [
        '.section __DATA_CONST,__const',
        '.balign 8',
        '.globl _verified_root_key',
        '_verified_root_key:',
        '.incbin "key.bin"',
    ]
    (work / 'policy_data.S').write_text('\n'.join(data) + '\n')
    subprocess.run([record['arguments'][0], '-target', TRIPLE, '-mkernel', '-c', 'policy_data.S', '-o', 'policy_data.o'],
                   cwd=work, check=True)
    # Authenticate the VROOTB01 sidecar from /chosen/memory-map/RootPolicies against the compiled-in anchor.
    handoff_src = '''#include <IOKit/IOService.h>
#include <IOKit/IODeviceTreeSupport.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <IOKit/IOLib.h>
#include <libkern/c++/OSData.h>
#include <vm/vm_kern.h>
#include <vm/vm_map.h>
#include <vm/vm_kern_xnu.h>
#include <mach/mach_vm.h>
#include "verified_root.h"
#include "VerifiedBlockPolicy.h"

extern "C" {
extern const uint8_t verified_root_key[];
extern const struct vr_crypto vr_xnu_crypto;
NativeVerifiedBlockPolicy verified_root_policies[16];
uint64_t verified_root_policy_count;
bool pagani_ufs_load_root_policies(void);
}

static uint64_t read64(const uint8_t *p)
{
    uint64_t n = 0;
    for (unsigned i = 0; i != 8; ++i) n |= uint64_t(p[i]) << (i * 8);
    return n;
}

extern "C" bool pagani_ufs_load_root_policies(void)
{
    if (verified_root_policy_count) return true;
    IORegistryEntry *entry = IORegistryEntry::fromPath("/chosen/memory-map", gIODTPlane);
    if (!entry) return false;
    OSData *property = OSDynamicCast(OSData, entry->getProperty("RootPolicies"));
    uint64_t physical = 0, length = 0;
    if (property && property->getLength() == 16) {
        const auto *data = static_cast<const uint8_t *>(property->getBytesNoCopy());
        physical = read64(data);
        length = read64(data + 8);
    }
    entry->release();
    if (!physical || (physical & 4095) || length < 32 || length > 128ULL * 1024 * 1024 ||
        physical > UINT64_MAX - length) return false;
    IOMemoryDescriptor *descriptor = IOMemoryDescriptor::withPhysicalAddress(physical, length, kIODirectionIn);
    if (!descriptor) return false;
    IOMemoryMap *mapping = descriptor->map();
    if (!mapping) { descriptor->release(); return false; }
    vm_offset_t allocation = 0;
    const vm_size_t allocationBytes = round_page(static_cast<vm_size_t>(length));
    const kern_return_t allocated = kmem_alloc(kernel_map, &allocation, allocationBytes,
        static_cast<kma_flags_t>(KMA_KOBJECT | KMA_DATA), VM_KERN_MEMORY_SECURITY);
    if (allocated == KERN_SUCCESS)
        memcpy(reinterpret_cast<void *>(allocation), reinterpret_cast<const void *>(mapping->getVirtualAddress()), length);
    mapping->release();
    descriptor->release();
    if (allocated != KERN_SUCCESS) return false;
    if (mach_vm_protect(kernel_map, allocation, allocationBytes, TRUE, VM_PROT_READ) != KERN_SUCCESS) {
        kmem_free(kernel_map, allocation, allocationBytes);
        return false;
    }
    const auto *bytes = reinterpret_cast<const uint8_t *>(allocation);
    if (memcmp(bytes, "VROOTB01", 8) || read64(bytes + 8) != 1 || read64(bytes + 24) != length) {
        kmem_free(kernel_map, allocation, allocationBytes);
        return false;
    }
    const uint64_t count = read64(bytes + 16);
    if (!count || count > 16 || 32 + count * 16 > length) {
        kmem_free(kernel_map, allocation, allocationBytes);
        return false;
    }
    uint64_t cursor = 32 + count * 16;
    for (uint64_t i = 0; i != count; ++i) {
        const uint64_t offset = read64(bytes + 32 + i * 16);
        const uint64_t size = read64(bytes + 40 + i * 16);
        if (offset != cursor || size < VR_HEADER_BYTES + VR_SIGNATURE_BYTES || size > length - cursor) {
            kmem_free(kernel_map, allocation, allocationBytes);
            return false;
        }
        struct vr_view view = {};
        if (vr_open(bytes + offset, size, verified_root_key, 1, &vr_xnu_crypto, &view) != VR_OK) {
            kmem_free(kernel_map, allocation, allocationBytes);
            return false;
        }
        verified_root_policies[i] = {bytes + offset, size};
        cursor += size;
    }
    if (cursor != length) {
        kmem_free(kernel_map, allocation, allocationBytes);
        return false;
    }
    verified_root_policy_count = count;
    return true;
}
'''
    source = work / 'policy_index.cpp'
    source.write_text(handoff_src)
    compile_command = runpy.run_path(str(TREE / 'scripts/build-arm-platform.py'))['compile_command']
    cmd = compile_command(record, source, work / 'policy_index.o')
    subprocess.run([*cmd, '-g0', '-DNATIVE_VERIFIED_POLICY_HANDOFF=1', '-I', KIT / 'include'], cwd=record['directory'], check=True)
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
