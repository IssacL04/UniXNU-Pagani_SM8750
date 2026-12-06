#!/usr/bin/env python3
"""Verify the 22H384 absent-provider ApplePMGRNub contract and linked ArmDTPlatform publisher."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

PINNED_KERNELCACHE_SHA256 = '557ccde6e0a233594a7328df5177a77c2976e23e4c5dbb6132829bc0ed50fb70'

# Original 22H384 ApplePMGRNub absent-provider AON read (returns UINT32_MAX) and write (no-op)
# when the private provider pointer at nub+0x88 stays NULL.
CONTRACTS = {
    0xfffffff00916b680: [
        0xd503245f, 0xf9404400, 0xb40001a0, 0xf9400010, 0xaa0003f1,
        0xf2f9b431, 0xdac11a30, 0xd2814311, 0x8b110210, 0xf9400208,
        0xaa1003e1, 0xaa0803f0, 0xaa0103f1, 0xf2e7fcb1, 0xd71f0a11,
        0x12800000, 0xd65f03c0,
    ],
    0xfffffff0091695e4: [
        0xd503245f, 0xf9404400, 0xb40001a0, 0xf9400010, 0xaa0003f1,
        0xf2f9b431, 0xdac11a30, 0xd2814411, 0x8b110210, 0xf9400208,
        0xaa1003e2, 0xaa0803f0, 0xaa0203f1, 0xf2e3a5d1, 0xd71f0a11,
        0xd65f03c0,
    ],
}


def read_va(raw, address, count):
    if len(raw) < 32 or struct.unpack_from('<I', raw, 0)[0] != 0xfeedfacf:
        raise RuntimeError('Kernelcache is not a 64-bit Mach-O')
    if struct.unpack_from('<I', raw, 12)[0] != 12:
        raise RuntimeError('Kernelcache must be an MH_FILESET')
    at = 32
    has_pmgr = False
    found = None
    for _ in range(struct.unpack_from('<I', raw, 16)[0]):
        command, size = struct.unpack_from('<II', raw, at)
        if command == 0x19:  # LC_SEGMENT_64
            virtual, _, offset, backed = struct.unpack_from('<4Q', raw, at + 24)
            if virtual <= address and address + count <= virtual + backed:
                found = raw[offset + address - virtual:offset + address - virtual + count]
        elif command == 0x80000035:  # LC_FILESET_ENTRY
            nameoff = struct.unpack_from('<I', raw, at + 24)[0]
            name = raw[at + nameoff:at + size].split(b'\0', 1)[0]
            if name == b'com.apple.driver.ApplePMGR':
                has_pmgr = True
        at += size
    if not has_pmgr:
        raise RuntimeError('com.apple.driver.ApplePMGR is absent from the kernelcache fileset')
    if found is None:
        raise RuntimeError(f'PMGR contract address {address:#x} is outside the kernelcache')
    return found


def check_archive(archive):
    if not archive.is_file():
        raise RuntimeError(f'Missing ArmDTPlatform archive: {archive}')
    defined = set(
        line.split()[-1]
        for line in subprocess.check_output(['llvm-nm', '--defined-only', str(archive)], text=True).splitlines()
        if len(line.split()) >= 2
    )
    missing = {'_pagani_pmgr_start', '_pagani_pmgr_published'} - defined
    if missing:
        raise RuntimeError(f'{archive} lacks required PMGR publisher symbols: {sorted(missing)}')
    undefined = set(
        line.split()[-1]
        for line in subprocess.check_output(['llvm-nm', '--undefined-only', str(archive)], text=True).splitlines()
        if line.split()
    )
    if '_OSKextLoadKextWithIdentifier' not in undefined:
        raise RuntimeError(f'{archive} does not load com.apple.driver.ApplePMGR via OSKextLoadKextWithIdentifier')
    raw = archive.read_bytes()
    for token in (b'com.apple.driver.ApplePMGR\0', b'ApplePMGRNub\0', b'pagani-platform-power\0'):
        if token not in raw:
            raise RuntimeError(f'{archive} missing expected PMGR contract literal {token!r}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernelcache', type=Path, required=True)
    parser.add_argument('--archive', type=Path, default=Path('build/armdt-platform/libArmDTPlatform.a'))
    parser.add_argument('--report', type=Path, default=Path('build/armdt-platform/pmgr-contract.json'))
    args = parser.parse_args()

    raw = args.kernelcache.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PINNED_KERNELCACHE_SHA256:
        raise RuntimeError(f'PMGR qualification requires pinned 22H384 kernelcache ({PINNED_KERNELCACHE_SHA256}), got {digest}')

    for address, words in CONTRACTS.items():
        actual = read_va(raw, address, len(words) * 4)
        expected = struct.pack('<' + 'I' * len(words), *words)
        if actual != expected:
            raise RuntimeError(f'Original absent-provider PMGR contract changed at {address:#x}')

    check_archive(args.archive)

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps({
        'kernelcache': str(args.kernelcache.resolve()),
        'kernelcache_sha256': digest,
        'archive': str(args.archive.resolve()),
        'provider_offset': '0x88',
        'read': 'original null-provider path returns UINT32_MAX',
        'write': 'original null-provider path returns without a hardware operation',
        'qualified_functions': [hex(addr) for addr in CONTRACTS],
        'publisher_symbols': ['_pagani_pmgr_start', '_pagani_pmgr_published'],
    }, indent=2) + '\n')
    print(f'PASS: 22H384 absent-provider ApplePMGRNub contract verified ({len(CONTRACTS)} functions + {args.archive.name})')


if __name__ == '__main__':
    try:
        main()
    except RuntimeError as error:
        sys.exit(str(error))
