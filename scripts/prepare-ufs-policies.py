#!/usr/bin/env python3
"""Prepare and verify signed block policies for the selected donor's read-only OS windows."""
import argparse
import ctypes
import fcntl
import hashlib
import json
from pathlib import Path
import plistlib
import platform
import runpy
import struct
import subprocess
import tomllib
import uuid


class View(ctypes.Structure):
    _fields_ = [('hashes', ctypes.c_void_p), ('image_bytes', ctypes.c_uint64),
                ('block_count', ctypes.c_uint64), ('generation', ctypes.c_uint64),
                ('volume_uuid', ctypes.c_uint8 * 16), ('image_sha256', ctypes.c_uint8 * 32)]


def aea_windows(inputs, profile):
    settings = tomllib.loads(profile.read_text())
    digests, root = settings['ipsw']['sha256'], settings['root']
    windows = {}
    for receipt in inputs.glob('*.dmg.aea.json'):
        entry = json.loads(receipt.read_text())
        component = {'OS': 'OS', 'Cryptex1,SystemOS': 'SystemOS'}.get(entry['component'])
        if component is None:
            continue
        member = Path(entry['member']).name
        if (not entry.get('sha256') or digests.get(member) != entry['sha256']
                or member + '.json' != receipt.name or component in windows):
            raise ValueError(f'{component}: ambiguous or unpinned AEA input in {receipt}')
        source = inputs / Path(member).stem
        name = component.lower()
        digest = root[name + '_image_sha256']
        windows[component] = (name, source.name, source.stat().st_size,
                              root[name + '_volume_uuid'], digest, digest)
    if windows.keys() != {'OS', 'SystemOS'}:
        raise ValueError('Require the extracted OS and SystemOS AEA receipts and their decrypted disk images')
    target = settings['os']['arch'] + '-apple-ios' + settings['os']['ios_version']
    return target, (windows['OS'], windows['SystemOS'])


def root_offsets(path, windows):
    """Read the two read-only windows written by unixnu userdata and checked by NativeUfs."""
    with path.open('rb') as stream:
        header = stream.read(4096)
    if len(header) != 4096 or hashlib.sha256(header[:4064]).digest() != header[4064:]:
        raise ValueError('SHNGROOT header checksum mismatch')
    magic, version, count, size = struct.unpack_from('<8sIIQ', header)
    if (magic, version, count, size) != (b'SHNGROOT', 1, len(windows), path.stat().st_size):
        raise ValueError('Expected a version-1 SHNGROOT image with both donor windows')
    expected = {name: (nbytes, raw) for name, _, nbytes, _, _, raw in windows}
    offsets, end = {}, 4096
    for i in range(count):
        label, start, length, block, flags, digest = struct.unpack_from('<32sQQII32s', header, 24 + i * 128)
        name = {b'OS': 'os', b'SystemOS': 'systemos'}.get(label.rstrip(b'\0'))
        if (name in offsets or expected.get(name) != (length, digest.hex()) or start < end
                or start % 4096 or start + length > size or (block, flags) != (512, 1)):
            raise ValueError(f'SHNGROOT window {i} does not match the selected donor or image bounds')
        offsets[name], end = start, start + length
    return offsets


def prepare(tree, inputs, openssl, profile=None, userdata=None):
    kit = tree / 'kits/PaganiVerifiedRoot'
    host = tree / 'build/verified-root-host'
    windows = (
        ('os', '044-76040-038.dmg', 6077580800, '04769D26-2CA0-4825-B443-E2E5F88300F2',
         '3f99b859c9728379110b66657c7b15285bcb1925ad8b5726542e2cdcf8b1028d',
         'e5634d04a8ac35f024845f583394e0a35deb26a04cb0c00286a8674e25a9a4f2'),
        ('systemos', '044-76034-038.dmg', 3303014400, '8846FE78-2910-4297-AF97-D59BB6F8FC16',
         'b4908cde41d23e6bc05e6af51a2c9eeb00cf0f863a6a18b1600c96a3fd70414f',
         'b4908cde41d23e6bc05e6af51a2c9eeb00cf0f863a6a18b1600c96a3fd70414f'),
    )
    target = 'arm64-apple-ios17.0'
    if profile is not None:
        target, windows = aea_windows(inputs, profile)
    offsets = root_offsets(userdata, windows) if userdata else {}
    subprocess.run(['python3', kit / 'tests/check.py', '--output', host,
                    '--openssl-prefix', openssl, '--target', target], check=True)
    make = runpy.run_path(str(kit / 'tools/manifest.py'))['make']
    native = ctypes.CDLL(str(host / 'verified-root.dylib'))
    native.vr_host_open.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                                    ctypes.c_uint64, ctypes.POINTER(View)]
    native.vr_host_block.argtypes = [ctypes.POINTER(View), ctypes.c_uint64,
                                     ctypes.c_void_p, ctypes.c_size_t]
    for name, filename, size, identity, source_digest, raw_digest in windows:
        source = inputs / filename
        with source.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != source_digest:
                raise ValueError(f'{name}: IPSW input hash mismatch')
        device = None
        if source_digest == raw_digest:
            raw = source
        elif platform.system() == 'Linux':
            raw = source.with_suffix('.raw')
            if raw.stat().st_size != size:
                raise ValueError('os: decoded raw image has the wrong size')
        else:
            attached = plistlib.loads(subprocess.check_output([
                'hdiutil', 'attach', '-nomount', '-readonly', '-noautofsck', '-plist', source]))
            device, = [e['dev-entry'] for e in attached['system-entities']
                       if e.get('content-hint') == 'GUID_partition_scheme']
            raw = Path(device.replace('/dev/disk', '/dev/rdisk'))
        out = tree / ('build/verified-root-' + name)
        try:
            (out / 'verification.json').unlink(missing_ok=True)
            with raw.open('rb') as stream:
                record = make(stream, size, host / 'keys/owner.pem', host / 'keys/owner-public.pem',
                              uuid.UUID(identity), 1, out)
            if record['image_sha256'] != raw_digest:
                raise ValueError(f'{name}: decoded image differs from the deployed window')
            envelope = ctypes.create_string_buffer((out / 'manifest.bin').read_bytes())
            key = ctypes.create_string_buffer((out / 'trusted-key.bin').read_bytes())
            view = View()
            if native.vr_host_open(envelope, len(envelope) - 1, key, 1, ctypes.byref(view)):
                raise ValueError(f'{name}: C signature verification failed')
            if view.image_bytes != size or bytes(view.volume_uuid) != uuid.UUID(identity).bytes:
                raise ValueError(f'{name}: signed geometry or identity mismatch')
            indices = [0, 1, view.block_count // 2, view.block_count - 1]
            samples, lengths, complete = [], [], hashlib.sha256()
            with (userdata or raw).open('rb') as stream:
                stream.seek(offsets.get(name, 0))
                for index in range(view.block_count):
                    block = stream.read(min(4096, size - index * 4096))
                    if native.vr_host_block(ctypes.byref(view), index, block, len(block)):
                        raise ValueError(f'{name}: C block verification failed at {index}')
                    complete.update(block)
                    if index in indices:
                        samples.append(block.ljust(4096, b'\0'))
                        lengths.append(len(block))
                if (not userdata and stream.read(1)) or complete.hexdigest() != raw_digest:
                    raise ValueError(f'{name}: complete readback mismatch')
            (out / 'original-samples.bin').write_bytes(b''.join(samples))
            record.update(blocks_verified=view.block_count, kernel_target=target, actual_sample_indices=indices,
                          actual_sample_lengths=lengths, real_c_signature_and_block_verification=True,
                          host_only=True, boot_root_authenticated=False, hardware_tested=False)
            with (out / 'manifest.bin').open('rb') as signed:
                record['manifest_sha256'] = hashlib.file_digest(signed, 'sha256').hexdigest()
            if userdata:
                record['verified_userdata_offset'] = offsets[name]
            temporary = out / 'verification.json.tmp'
            temporary.write_text(json.dumps(record, indent=2) + '\n')
            temporary.replace(out / 'verification.json')
            print(f'PASS: {name}: pinned image, actual RSA and {view.block_count} blocks verified')
        finally:
            if device:
                subprocess.run(['hdiutil', 'detach', device], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--inputs', type=Path, required=True)
    parser.add_argument('--openssl-prefix', type=Path, required=True)
    parser.add_argument('--profile', type=Path, help='OS profile with pinned AEA members and raw APFS digests (22H384)')
    parser.add_argument('--userdata', type=Path, help='Verify every signed block from the assembled SHNGROOT image')
    args = parser.parse_args()
    tree = args.tree.resolve()
    (tree / 'build').mkdir(parents=True, exist_ok=True)
    with (tree / 'build/verified-root.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prepare(tree, args.inputs.resolve(), args.openssl_prefix.resolve(), args.profile, args.userdata)
