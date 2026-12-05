#!/usr/bin/env python3
"""Verify 22H384 launch executables and their complete dyld cache from the packed UFS windows."""
import argparse
import ctypes
from ctypes.util import find_library
import hashlib
import json
import mmap
from pathlib import Path
import plistlib
import re
import runpy
import struct
import subprocess
import sys
import tempfile
import tomllib
import uuid

CACHE = 'System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64e'
VERSION = 'System/Library/CoreServices/SystemVersion.plist'
POWERD = 'System/Library/CoreServices/powerd.bundle/powerd'
PROGRAMS = {'sbin/launchd': 2, 'usr/lib/dyld': 7, 'usr/libexec/backboardd': 2, POWERD: 2,
            'System/Library/CoreServices/SpringBoard.app/SpringBoard': 2}
FRAMEWORKS = ('Metal', 'Network', 'CoreAudio')
FLASHLIGHT_BUNDLE = 'System/Library/ControlCenter/Bundles/FlashlightModule.bundle'
FLASHLIGHT_EXECUTABLE = 'FlashlightModule'


def unpack_bitmap(image, member, output, tmp, library):
    """Read a type-14 decmpfs resource fork when 7-Zip cannot decode the data stream."""
    command = ['7z', 'x', '-tAPFS', '-so', image]
    attr = subprocess.check_output([*command, member + ':com.apple.decmpfs'])
    if len(attr) != 16 or struct.unpack_from('<II', attr) != (0x636d7066, 14):
        raise ValueError(f'{member}: missing or unsupported APFS compressed stream')
    size, = struct.unpack_from('<Q', attr, 8)
    fork = tmp / 'resource-fork'
    with fork.open('wb') as stream:
        subprocess.run([*command, member + ':com.apple.ResourceFork'], stdout=stream, check=True)
    if not library:
        raise ValueError(f'{member}: pass --libzbitmap for APFS compression type 14')
    decode = ctypes.CDLL(library).zbm_decompress
    decode.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                       ctypes.POINTER(ctypes.c_size_t)]
    block = 65536
    count = (size + block - 1) // block
    table_size = 4 * (count + 1)
    with fork.open('rb') as stream, output.open('wb') as dest:
        if not count or table_size > fork.stat().st_size:
            raise ValueError(f'{member}: invalid resource fork table')
        offsets = struct.unpack(f'<{count + 1}I', stream.read(table_size))
        if offsets[0] != table_size or offsets[-1] != fork.stat().st_size:
            raise ValueError(f'{member}: invalid compressed chunk extent')
        buffer = ctypes.create_string_buffer(block)
        for i, (start, end) in enumerate(zip(offsets, offsets[1:])):
            if not start < end <= offsets[-1]:
                raise ValueError(f'{member}: invalid compressed chunk {i}')
            packed = stream.read(end - start)
            expected = min(block, size - i * block)
            # A leading 0xff marks a stored chunk, including incompressible signature pages.
            if packed[:1] == b'\xff' and len(packed) == expected + 1:
                dest.write(packed[1:])
                continue
            used = ctypes.c_size_t()
            if decode(buffer, expected, packed, len(packed), ctypes.byref(used)) or used.value != expected:
                raise ValueError(f'{member}: cannot decode LZBitmap chunk {i}')
            dest.write(buffer.raw[:expected])
    fork.unlink()


def extract(image, member, tmp, library=None):
    output = tmp / 'member.bin'
    with output.open('wb') as stream:
        run = subprocess.run(['7z', 'x', '-tAPFS', '-so', image, member], stdout=stream, stderr=subprocess.PIPE)
    if run.returncode:
        unpack_bitmap(image, member, output, tmp, library)
    if not output.stat().st_size:
        raise ValueError(f'{member}: empty or missing file')
    return output


def volume_identity(image, expected):
    # Ask the same APFS reader that extracts the files to identify its mounted volume.
    # The top-level ID in its listing identifies the container.
    listing = subprocess.check_output(['7z', 'l', '-slt', '-tAPFS', image, VERSION], text=True)
    header = listing.split('\n----------\n', 1)[0]
    ids = re.findall(r'^vol_uuid: ([0-9a-fA-F]{32})$', header, re.MULTILINE)
    if len(ids) != 1 or uuid.UUID(ids[0]) != uuid.UUID(expected):
        raise ValueError(f'{image}: APFS volume UUIDs {ids} differ from the configured root volume {expected}')
    return str(uuid.UUID(ids[0])).upper()


def check_signature(data, offset, size, trusted, page_shift):
    if not (0 < offset < len(data) and 12 <= size <= len(data) - offset):
        raise ValueError('bad embedded signature extent')
    sig = data[offset:offset + size]
    magic, length, items = struct.unpack_from('>III', sig)
    if magic != 0xfade0cc0 or not 12 + 8 * items <= length <= len(sig):
        raise ValueError('invalid signature SuperBlob')
    at, = [at for slot, at in struct.iter_unpack('>II', sig[12:12 + 8 * items]) if slot == 0]
    if not 12 + 8 * items <= at <= length - 64:
        raise ValueError('missing primary CodeDirectory')
    magic, cd_size, version, _, hashes, _, _, slots, limit = struct.unpack_from('>9I', sig, at)
    if magic != 0xfade0c02 or not 64 <= cd_size <= length - at:
        raise ValueError('invalid CodeDirectory extent')
    cd = sig[at:at + cd_size]
    if version >= 0x20300:
        limit = struct.unpack_from('>Q', cd, 56)[0] or limit
    hash_size, hash_type, _, shift = cd[36:40]
    page = 1 << page_shift
    if ((hash_size, hash_type, shift) != (32, 2, page_shift) or limit != offset
            or slots != (limit + page - 1) // page or hashes + slots * hash_size > cd_size
            or struct.unpack_from('>I', cd, 44)[0]):
        raise ValueError('unexpected signed range, page table or hash type')
    cdhash = hashlib.sha256(cd).digest()[:20]
    if (cdhash, hash_type) not in trusted:
        raise ValueError('CodeDirectory absent from the original trust cache for this volume')
    for i in range(slots):
        actual = hashlib.sha256(data[i * page:min((i + 1) * page, limit)]).digest()
        if actual != cd[hashes + i * hash_size:hashes + (i + 1) * hash_size]:
            raise ValueError(f'original signature mismatch at page {i}')
    return dict(cdhash=cdhash.hex(), page_bytes=page, verified_pages=slots, signed_bytes=limit)


def check_program(data, kind, trusted):
    magic, cpu, subtype, filetype, count, size = struct.unpack_from('<6I', data)
    if (magic, cpu, subtype, filetype) != (0xfeedfacf, 0x100000c, 0x80000002, kind):
        raise ValueError('expected a 22H384 arm64e executable or dynamic linker')
    at, end = 32, 32 + size
    if end > len(data):
        raise ValueError('truncated Mach-O commands')
    signatures, versions, loaders = [], [], []
    for _ in range(count):
        cmd, length = struct.unpack_from('<II', data, at)
        if length < 8 or length % 8 or at + length > end:
            raise ValueError('invalid Mach-O load command')
        if cmd == 0x1d:
            signatures.append(struct.unpack_from('<II', data, at + 8))
        elif cmd == 0x32:
            versions.append(struct.unpack_from('<II', data, at + 8))
        elif cmd == 0xe:
            name, = struct.unpack_from('<I', data, at + 8)
            loaders.append(data[at + name:at + length].split(b'\0', 1)[0])
        at += length
    if at != end or (kind == 2 and loaders != [b'/usr/lib/dyld']):
        raise ValueError('invalid commands or dynamic linker path')
    (platform, minimum), = versions
    if platform != 2 or minimum >> 16 != 18:
        raise ValueError('expected iOS 18 deployment')
    (offset, size), = signatures
    return check_signature(data, offset, size, trusted, 12)


def cache_mappings(data, signed_end, region, expected_base):
    table, count = struct.unpack_from('<II', data, 312)
    entry = struct.Struct('<6Q2I')  # dyld_cache_mapping_and_slide_info
    if not count or table < 320 or table + count * entry.size > signed_end:
        raise ValueError('invalid signed cache mapping table')
    mappings = []
    for addr, size, fileoff, slideoff, slidesize, flags, maxprot, prot in entry.iter_unpack(
            data[table:table + count * entry.size]):
        if (not size or (addr | size | fileoff) % 16384 or fileoff + size > signed_end
                or addr < region[0] or addr + size > region[1] or prot & ~maxprot):
            raise ValueError(f'invalid 22H384 cache mapping at {addr:#x}')
        mapping = dict(address=addr, bytes=size, file_offset=fileoff)
        mappings.append(mapping)
        if not slidesize and not slideoff:
            continue
        if not slideoff or slidesize < 24 or slideoff + slidesize > signed_end:
            raise ValueError('invalid signed slide info extent')
        version, page, pages, base = struct.unpack_from('<III4xQ', data, slideoff)
        if (version != 5 or page != 16384 or pages * page != size or base != region[0]
                or 24 + pages * 2 > slidesize):
            raise ValueError('unexpected 22H384 slide info geometry')
        counts = [0, 0, 0]  # plain, authenticated instruction, authenticated data
        addr_div = 0
        starts = struct.iter_unpack('<H', data[slideoff + 24:slideoff + 24 + pages * 2])
        for i, (offset,) in enumerate(starts):
            if offset == 0xffff:
                continue
            start = fileoff + i * page
            while True:
                if offset % 8 or offset > page - 8:
                    raise ValueError(f'fixup outside its signed slide page at {addr + i * page:#x}')
                word, = struct.unpack_from('<Q', data, start + offset)
                if word >> 63:
                    if not flags & 1:
                        raise ValueError('authenticated fixup in a mapping without the auth flag')
                    counts[1 + ((word >> 51) & 1)] += 1
                    addr_div += (word >> 50) & 1
                else:
                    counts[0] += 1
                delta = (word >> 52) & 0x7ff
                if not delta:
                    break
                offset += delta * 8
        mapping['slide'] = dict(version=version, page_bytes=page, pages=pages,
                                plain=counts[0], instruction_auth=counts[1], data_auth=counts[2],
                                address_diverse=addr_div)
    if mappings[0]['address'] != expected_base or mappings[0]['file_offset'] != 0:
        raise ValueError('cache mapping disagrees with the signed subcache address')
    return mappings


def check_caches(image, tmp, trusted, library):
    main = extract(image, CACHE, tmp).read_bytes()
    magic = b'dyld_v1  arm64e\0'
    if main[:16] != magic:
        raise ValueError('expected the arm64e dyld shared cache')
    offset, size = struct.unpack_from('<QQ', main, 40)
    results = {CACHE: check_signature(main, offset, size, trusted, 14)}
    base, span = struct.unpack_from('<QQ', main, 224)
    region = (base, base + span)
    results[CACHE]['mappings'] = cache_mappings(main, offset, region, base)
    # Check each framework's install name in the signed dyld_cache_image_info array.
    images, image_count = struct.unpack_from('<II', main, 448)
    image_info = struct.Struct('<QQQII')
    if not images or images + image_count * image_info.size > offset:
        raise ValueError('invalid dyld image table')
    names = set()
    for _, _, _, path, _ in image_info.iter_unpack(main[images:images + image_count * image_info.size]):
        end = main.find(b'\0', path, offset)
        if end <= path:
            raise ValueError('invalid dyld image path')
        names.add(main[path:end])
    frameworks = [f'/System/Library/Frameworks/{name}.framework/{name}' for name in FRAMEWORKS]
    if any(path.encode() not in names for path in frameworks):
        raise ValueError('a required system framework is missing from the dyld image table')
    flashlight_path = f'/{FLASHLIGHT_BUNDLE}/{FLASHLIGHT_EXECUTABLE}'
    if flashlight_path.encode() not in names:
        raise ValueError('Control Center flashlight executable missing from the signed dyld image table')
    # dyld_cache_header.subCacheArrayOffset/Count and dyld_subcache_entry in Apple's dyld_cache_format.h.
    table, count = struct.unpack_from('<II', main, 392)
    entry = struct.Struct('<16sQ32s')
    if not count or table + count * entry.size > offset:
        raise ValueError('invalid signed subcache table')
    for expected_uuid, vm_offset, name in entry.iter_unpack(main[table:table + count * entry.size]):
        suffix = name.rstrip(b'\0').decode('ascii')
        if not re.fullmatch(r'\.\d+(?:\.[a-z]+)?', suffix) or CACHE + suffix in results:
            raise ValueError(f'invalid or duplicate subcache suffix {suffix!r}')
        path = extract(image, CACHE + suffix, tmp, library)
        with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            if data[:16] != magic or data[88:104] != expected_uuid:
                raise ValueError(f'{suffix}: wrong cache architecture or UUID')
            offset, size = struct.unpack_from('<QQ', data, 40)
            results[CACHE + suffix] = check_signature(data, offset, size, trusted, 14)
            results[CACHE + suffix]['mappings'] = cache_mappings(data, offset, region, base + vm_offset)
    ranges = sorted((m['address'], m['address'] + m['bytes']) for f in results.values() for m in f['mappings'])
    if any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
        raise ValueError('overlapping signed dyld cache mappings')
    return results, frameworks, flashlight_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('tree', 'inputs', 'userdata', 'profile'):
        parser.add_argument('--' + flag, required=True, type=Path)
    parser.add_argument('--libzbitmap', default=find_library('zbitmap'),
                        help='shared library for type-14 APFS files when 7-Zip lacks the codec')
    args = parser.parse_args()
    tree = args.tree.resolve()
    sys.path.insert(0, str(tree / 'scripts'))
    from unixnu.ipsw import im4p_payload
    profile = tomllib.loads(args.profile.read_text())
    if profile['ipsw']['build'] != '22H384':
        parser.error('expected the 22H384 profile')
    helper = runpy.run_path(str(Path(__file__).with_name('prepare-ufs-policies.py')))
    _, windows = helper['aea_windows'](args.inputs, args.profile)
    offsets = helper['root_offsets'](args.userdata, windows)
    report = tree / 'build/ios18-root-userspace.json'
    report.unlink(missing_ok=True)
    results = {}
    with tempfile.TemporaryDirectory(dir=tree / 'build') as directory, args.userdata.open('rb') as packed:
        tmp = Path(directory)
        for name, dmg, size, identity, _, digest in windows:
            image = tmp / 'volume.apfs'
            packed.seek(offsets[name])
            sha = hashlib.sha256()
            with image.open('wb') as target:
                remaining = size
                while remaining:
                    chunk = packed.read(min(8 << 20, remaining))
                    if not chunk:
                        raise ValueError(f'truncated {name} window')
                    target.write(chunk)
                    sha.update(chunk)
                    remaining -= len(chunk)
            if sha.hexdigest() != digest:
                raise ValueError(f'{name}: UFS window differs from pinned image')
            volume_uuid = volume_identity(image, identity)
            version = plistlib.loads(extract(image, VERSION, tmp).read_bytes())
            if (version['ProductBuildVersion'], version['ProductVersion']) != ('22H384', '18.7.11'):
                raise ValueError(f'{name}: unexpected system version')
            member = dmg + '.aea.trustcache'
            wrapper = (args.inputs / member).read_bytes()
            if hashlib.sha256(wrapper).hexdigest() != profile['ipsw']['sha256'][member]:
                raise ValueError(f'{name}: trust cache differs from IPSW pin')
            module = im4p_payload(wrapper, expected_type=b'trst' if name == 'os' else b'trcs')
            if (len(module) < 24 or struct.unpack_from('<I', module)[0] != 2
                    or 24 + struct.unpack_from('<I', module, 20)[0] * 24 != len(module)):
                raise ValueError(f'{name}: invalid original trust cache')
            trusted = {(cdhash, kind) for cdhash, kind in struct.iter_unpack('<20sB3x', module[24:])}
            volume = dict(volume_uuid=volume_uuid, volume_sha256=digest, trust_cache_member=member)
            if name == 'os':
                info = plistlib.loads(extract(image, FLASHLIGHT_BUNDLE + '/Info.plist', tmp).read_bytes())
                capabilities = info['UIRequiredDeviceCapabilities']
                if (info['CFBundleIdentifier'] != 'com.apple.control-center.FlashlightModule' or
                        info['CFBundleExecutable'] != FLASHLIGHT_EXECUTABLE or
                        set(capabilities) != {'camera-flash', 'arm64'}):
                    raise ValueError('unexpected Control Center flashlight identity or device requirements')
                volume['flashlight_required_capabilities'] = capabilities
                files = {}
                for path, kind in PROGRAMS.items():
                    member_file = extract(image, path, tmp)
                    files[path] = check_program(member_file.read_bytes(), kind, trusted)
                    if path == POWERD:
                        test = tree / 'drivers/PaganiBattery/Test/check-pagani-battery-host.py'
                        files[path]['power_source_keys'] = runpy.run_path(str(test))['check_powerd'](member_file)
            else:
                files, volume['frameworks'], volume['flashlight_image'] = check_caches(image, tmp, trusted, args.libzbitmap)
                mappings = [m for member in files.values() for m in member['mappings']]
                slides = [m['slide'] for m in mappings if 'slide' in m]
                volume['slide_totals'] = {field: sum(s[field] for s in slides)
                                          for field in ('pages', 'plain', 'instruction_auth', 'data_auth', 'address_diverse')}
                print(f"PASS: {len(mappings)} mappings, {len(slides)} slide tables, {volume['slide_totals']}", flush=True)
            results[name] = dict(volume, files=files)
            pages = sum(f['verified_pages'] for f in files.values())
            print(f'PASS: {name}: {len(files)} files and {pages} original signed pages', flush=True)
        result = dict(build='22H384', hardware_tested=False, volumes=results)
        candidate = tmp / report.name
        candidate.write_text(json.dumps(result, indent=2) + '\n')
        candidate.replace(report)


if __name__ == '__main__':
    main()
