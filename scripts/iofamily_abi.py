"""Read-only comparison of public C++ class tables with a registered donor IOKit class."""
from pathlib import Path
import struct
import sys

from kernel_target import check_object

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / 'kits/XnuPrelink'))
from kc_image import Image, scan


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


def match_donor(data, signatures, getter_index, family, base, *, instance_bytes=None):
    """Qualify the matching vtable by the metaclass that registers the exact public class name."""
    donor = Image(data)
    member = Image(data, donor.entries[family][1])
    const = next(s for s in member.segments if s['name'] == '__DATA_CONST')
    text = next(s for s in member.segments if s['name'] == '__TEXT_EXEC')
    starts = member.function_starts()
    class_references = set()
    registrations = set()
    for start, end in zip(starts, starts[1:] + [text['va'] + text['filesize']]):
        code = donor.read(start, end - start)
        calls, refs, _ = scan(code, start)
        named = [at for at, target, kind in refs if kind == 'add' and member.cstring(target) == base]
        if named:
            class_references.update(target for _, target, _ in refs)
        if instance_bytes is not None:
            for at in named:
                # OSMetaClass(this, name, super, sizeof(class)): the 22H384 constructors
                # load the name into x1, the superclass into x2 and the byte count into w3.
                if at + 20 > end:
                    continue
                name, page, load, size = struct.unpack_from('<4I', code, at - start)
                if (name & 0xffc003ff, page & 0x9f00001f, load & 0xffc003ff, size & 0xffe0001f) != (
                        0x91000021, 0x90000002, 0xf9400042, 0x52800003):
                    continue
                registrations.update((target, (size >> 5) & 0xffff)
                                     for site, target, link in calls if link and site == at + 16)
    if instance_bytes is not None and (len(registrations) != 1 or {size for _, size in registrations} != {instance_bytes}):
        raise ValueError(f'{base}: registered instance size differs from public {instance_bytes}-byte layout')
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
        raise ValueError(f'{family}: expected one registered {base} with the compiled ABI, found {matches}')
