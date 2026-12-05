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


def match_donor(data, signatures, getter_index, family, base):
    """Qualify the matching vtable by the metaclass that registers the exact public class name."""
    donor = Image(data)
    member = Image(data, donor.entries[family][1])
    const = next(s for s in member.segments if s['name'] == '__DATA_CONST')
    text = next(s for s in member.segments if s['name'] == '__TEXT_EXEC')
    starts = member.function_starts()
    class_references = set()
    for start, end in zip(starts, starts[1:] + [text['va'] + text['filesize']]):
        refs = scan(donor.read(start, end - start), start)[1]
        if any(member.cstring(target) == base for _, target, _ in refs):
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
        raise ValueError(f'{family}: expected one registered {base} with the compiled ABI, found {matches}')
