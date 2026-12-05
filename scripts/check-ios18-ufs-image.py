#!/usr/bin/env python3
"""Read both signed 22H384 windows through NativeUfs at the board's deployment offset."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import tomllib
import uuid


def main():
    board = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True, help='materialized kernel build tree')
    parser.add_argument('--userdata', type=Path, required=True, help='packed SHNGROOT image')
    parser.add_argument('--openssl-prefix', type=Path, default=Path('/usr'))
    args = parser.parse_args()
    build = args.tree.resolve() / 'build'
    kit = board / 'kits/PaganiVerifiedRoot'
    ufs = board / 'drivers/NativeUfs'
    openssl = args.openssl_prefix
    target = 'ios-18.7.11-22H384'
    root = tomllib.loads((board / 'profiles/os' / target / 'profile.toml').read_text())['root']
    config = tomllib.loads((board / 'board.toml').read_text())
    partition = config['userdata']
    window = config['os_overrides'][target]['userdata']
    capture = board / 'sysinfo/stage6-20261022'
    geometry = json.loads((capture / 'geometry.json').read_text())
    if geometry['logical_block_bytes'] != 4096 or geometry['lun'] != 0:
        raise ValueError('Root reader requires a 4 KiB LUN 0 capture')
    defines = []
    for role in ('OS', 'SystemOS'):
        identity = uuid.UUID(root[role.lower() + '_volume_uuid'])
        values = ','.join(str(byte) for byte in identity.bytes)
        defines.append(f'-DUFS_ROOT_{role.upper()}_UUID={{{values}}}')
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        anchor = work / 'anchor.bin'
        public_anchor = runpy.run_path(str(kit / 'tools/manifest.py'))['public_anchor']
        anchor.write_bytes(public_anchor(build / 'verified-root-host/keys/owner-public.pem'))
        flags = ['-Wall', '-Wextra', '-Werror', '-O2', '-I', kit / 'include', '-I', openssl / 'include']
        objects = []
        for source in (kit / 'src/verified_root.c', kit / 'tests/openssl_provider.c'):
            obj = work / (source.stem + '.o')
            subprocess.run(['clang', '-std=c11', *flags, '-c', source, '-o', obj], check=True)
            objects.append(obj)
        binary = work / 'packed-root'
        subprocess.run(['clang++', '-std=c++17', *flags, *defines, ufs / 'tests/PackedRoot.cpp', *objects,
                        '-L', openssl / 'lib', '-lcrypto', '-o', binary], check=True)
        result = subprocess.check_output([
            binary, capture / 'sda-primary-gpt.bin', args.userdata, str(partition['first_lba']),
            str(partition['last_lba']), str(window['base_mib']), str(window['limit_mib']), partition['partition'],
            str(geometry['disk_bytes'] // 4096 - 1), build / 'verified-root-os/manifest.bin',
            build / 'verified-root-systemos/manifest.bin', anchor], text=True)
    digests = {}
    for line in result.splitlines():
        name, length, digest = line.split()
        print(f'{name} {int(length):,} bytes SHA256 {digest}')
        digests[name] = digest
    if digests != {name: root[name.lower() + '_image_sha256'] for name in ('OS', 'SystemOS')}:
        raise ValueError('Verified root readback differs from the selected profile')


if __name__ == '__main__':
    main()
