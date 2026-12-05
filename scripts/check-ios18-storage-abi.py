#!/usr/bin/env python3
"""Compare the compiled UFS vtable with public IOStorageFamily-323 and the 22H384 donor."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import struct
import subprocess
import sys

from kernel_target import TRIPLE, check_object

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / 'kits/XnuPrelink'))
from kc_image import Image, scan

FAMILY = 'com.apple.iokit.IOStorageFamily'
BASE = 'IOBlockStorageDevice'
REVISION = '1b96f8f04b9dff4dc0277ac43625bf694e62c5aa'


def object_slots(path, table):
    """Read the authenticated pointer relocations and the public methods named by them."""
    data = path.read_bytes()
    check_object(data, path.name)
    cursor, sections = 32, []
    symtab = None
    for _ in range(struct.unpack_from('<I', data, 16)[0]):
        cmd, size = struct.unpack_from('<II', data, cursor)
        if cmd == 0x19:  # LC_SEGMENT_64
            for index in range(struct.unpack_from('<I', data, cursor + 64)[0]):
                sections.append(struct.unpack_from('<QQ4I', data, cursor + 72 + 80 * index + 32))
        elif cmd == 2:  # LC_SYMTAB
            symtab = struct.unpack_from('<4I', data, cursor + 8)
        cursor += size
    if symtab is None:
        raise ValueError(f'{path.name} has no Mach-O symbol table')
    symoff, nsyms, stroff, _ = symtab
    names, tables = [], []
    for index in range(nsyms):
        string, kind, _, _, value = struct.unpack_from('<IBBHQ', data, symoff + 16 * index)
        name = data[stroff + string:data.index(b'\0', stroff + string)].decode()
        names.append(name)
        if kind & 0x0e == 0x0e and name == table:
            tables.append(value + 16)  # skip the offset-to-top and RTTI entries
    start, = tables
    va, _, fileoff, _, reloff, count = next(s for s in sections if s[0] <= start < s[0] + s[1])
    methods = {}
    for offset, info in struct.iter_unpack('<II', data[reloff:reloff + 8 * count]):
        if info >> 28 == 11 and info & (1 << 27):  # external ARM64_RELOC_AUTHENTICATED_POINTER
            value, = struct.unpack_from('<Q', data, fileoff + offset)
            signature = (value >> 63, value >> 49 & 3, value >> 32 & 0xffff, value >> 48 & 1)
            methods[va + offset] = (names[info & 0xffffff], signature)
    slots = []
    while start + 8 * len(slots) in methods:
        slots.append(methods[start + 8 * len(slots)])
    return slots


def match_donor(data, signatures, getter_index):
    """Qualify the matching vtable by the metaclass that registers the exact public class name."""
    donor = Image(data)
    member = Image(data, donor.entries[FAMILY][1])
    const = next(s for s in member.segments if s['name'] == '__DATA_CONST')
    text = next(s for s in member.segments if s['name'] == '__TEXT_EXEC')
    starts = member.function_starts()
    class_references = set()
    for start, end in zip(starts, starts[1:] + [text['va'] + text['filesize']]):
        refs = scan(donor.read(start, end - start), start)[1]
        if any(member.cstring(target) == BASE for _, target, _ in refs):
            class_references.update(target for _, target, _ in refs)
    fixups = donor.fixups()
    matches = 0
    for start, fixup in fixups.items():
        if not const['va'] <= start <= const['va'] + const['size'] - 8 * len(signatures):
            continue
        if fixup[1:] != signatures[0] or not all(fixups.get(start + i * 8, (None,))[1:] == sig
                                                  for i, sig in enumerate(signatures)):
            continue
        getter = fixups[start + 8 * getter_index][0]
        refs = scan(donor.read(getter, 16), getter)[1]
        if any(target in class_references for _, target, kind in refs if kind == 'add'):
            matches += 1
    if matches != 1:
        raise ValueError(f'{FAMILY}: expected one registered {BASE} with the compiled ABI, found {matches}')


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
    subprocess.run([*cmd, '-I', headers / 'include'], cwd=record['directory'], check=True)
    slots = object_slots(obj, '__ZTV20IOBlockStorageDevice')
    signatures = [s for _, s in slots]
    ufs = build / 'NativeUfs.o'
    if len(slots) != 190 or any(s[0] != 1 for s in signatures):
        raise ValueError('expected 190 authenticated slots in the public storage class')
    if [s for _, s in object_slots(ufs, '__ZTV14NativeUfsBlock')][:len(slots)] != signatures:
        raise ValueError('NativeUfsBlock authentication differs from its public base class')
    getter, = [i for i, (name, _) in enumerate(slots) if name == '__ZNK20IOBlockStorageDevice12getMetaClassEv']
    donor = args.kernelcache.read_bytes()
    digest = hashlib.sha256(donor).hexdigest()
    if digest != '557ccde6e0a233594a7328df5177a77c2976e23e4c5dbb6132829bc0ed50fb70':
        parser.error('expected the decompressed n841ap 22H384 kernelcache')
    match_donor(donor, signatures, getter)
    report.write_text(json.dumps(dict(source_revision=REVISION, kernelcache_sha256=digest, kernel_target=TRIPLE,
                                      driver_object_sha256=hashlib.sha256(ufs.read_bytes()).hexdigest(),
                                      base_object_sha256=hashlib.sha256(obj.read_bytes()).hexdigest(),
                                      authenticated_virtual_slots=len(slots), donor_metaclass=BASE,
                                      hardware_tested=False), indent=2) + '\n')
    print(f'PASS: {len(slots)} authenticated NativeUfsBlock slots match public {BASE} and its 22H384 donor class')


if __name__ == '__main__':
    main()
