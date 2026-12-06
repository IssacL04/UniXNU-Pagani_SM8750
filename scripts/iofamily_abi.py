"""Read-only comparison of public C++ class tables with a registered donor IOKit class."""
from pathlib import Path
import struct
import sys

from kernel_target import check_object

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / 'kits/XnuPrelink'))
from kc_image import Image, scan


def object_symbol(path, symbol):
    """Locate a defined symbol and its section in a kernel Mach-O object."""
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
        if kind & 0x0e == 0x0e and name == symbol:
            tables.append(value)
    start, = tables
    section = next(s for s in sections if s[0] <= start < s[0] + s[1])
    return data, start, section, names


def object_slots(path, table):
    """Read the authenticated pointer relocations and the public methods named by them."""
    data, start, (va, _, fileoff, _, reloff, count), names = object_symbol(path, table)
    start += 16  # skip the offset-to-top and RTTI entries
    methods = {}
    for offset, info in struct.iter_unpack('<II', data[reloff:reloff + 8 * count]):
        if info >> 28 == 11 and info & (1 << 27):  # external ARM64_RELOC_AUTHENTICATED_POINTER
            value, = struct.unpack_from('<Q', data, fileoff + offset)
            signature = pointer_signature(value)
            methods[va + offset] = (names[info & 0xffffff], signature)
    slots = []
    while start + 8 * len(slots) in methods:
        slots.append(methods[start + 8 * len(slots)])
    return slots


def pointer_signature(value):
    return (value >> 63, value >> 49 & 3, value >> 32 & 0xffff, value >> 48 & 1)


def match_user_client_dispatch(member, fixups, obj, symbol, count):
    """Match IOExternalMethodDispatch2022 argument checks, async flags, and authenticated action pointers."""
    data, va, (base, size, offset, _, reloc, nreloc), _ = object_symbol(obj, symbol)
    stride = 40
    if va + count * stride > base + size:
        raise ValueError('truncated external method table')
    auth = set()
    for off, info in struct.iter_unpack('<II', data[reloc:reloc + nreloc * 8]):
        position = base + off
        if va <= position < va + count * stride:
            if (position - va) % stride or info >> 28 != 11 or not info & (1 << 27):
                raise ValueError('unexpected relocation inside external method table')
            auth.add(position)
    rows = []
    for i in range(count):
        pos = va + i * stride
        raw = data[offset + pos - base:offset + pos - base + stride]
        value, = struct.unpack_from('<Q', raw)
        signature = pointer_signature(value) if pos in auth else None
        # This release uses per-operation entitlement checks in the client. The
        # optional table entitlement field is null in every entry on both sides.
        if any(raw[32:]) or (signature is None and value):
            raise ValueError('unexpected native external method pointer')
        rows.append((raw[8:], signature))

    const, = [s for s in member.sections if (s['segment'], s['name']) == ('__DATA_CONST', '__const')]
    contents = member.read(const['va'], const['size'])
    starts = set(member.function_starts())
    matches = 0
    for index in range(0, len(contents) - count * stride + 1, 8):
        for i, (checks, signature) in enumerate(rows):
            at = index + i * stride
            address = const['va'] + at
            target = fixups.get(address)
            if (contents[at + 8:at + stride] != checks or address + 32 in fixups or
                    (target[1:] if target else None) != signature or
                    (target is None and any(contents[at:at + 8]))):
                break
            if target and target[0] not in starts:
                break
        else:
            matches += 1
    if matches != 1:
        raise ValueError(f'{symbol}: expected one matching donor external method table, found {matches}')
    return count


def match_donor(data, signatures, getter_index, family, base, *, instance_bytes=None):
    """Qualify the matching vtable by the metaclass that registers the exact public class name."""
    donor = Image(data)
    member = Image(data, donor.entries[family][1])
    const = next(s for s in member.segments if s['name'] == '__DATA_CONST')
    text = next(s for s in member.segments if s['name'] == '__TEXT_EXEC')
    starts = member.function_starts()
    initializers = set()
    registrations = set()
    for start, end in zip(starts, starts[1:] + [text['va'] + text['filesize']]):
        code = donor.read(start, end - start)
        calls, refs, _ = scan(code, start)
        named = [at for at, target, kind in refs if kind == 'add' and member.cstring(target) == base]
        for at in named:
            if at + 20 > end:
                continue
            name, page, load, size = struct.unpack_from('<4I', code, at - start)
            if name & 0xffc003ff != 0x91000021:  # add x1, x1, name@PAGEOFF
                continue
            # OSMetaClass(this, name, super, sizeof(class)). External superclasses
            # use a GOT load, while classes in the same family use a direct address.
            if (page & 0x9f00001f == 0x90000002 and load & 0xffc003ff in (0xf9400042, 0x91000042)
                    and size & 0xffe0001f == 0x52800003):
                registrations.update((target, (size >> 5) & 0xffff)
                                     for site, target, link in calls if link and site == at + 16)
            # A static initializer can register multiple classes. Bind the getter to
            # the address passed as "this" for this name, not every address it uses.
            address = next((value for site, value, kind in refs if site == at - 8 and kind == 'add'), None)
            call = next(((site, target) for site, target, link in calls if link and at < site <= at + 24), None)
            if address is not None and call:
                site, target = call
                reg = struct.unpack_from('<I', code, at - start - 8)[0] & 31
                args = struct.iter_unpack('<I', code[at - start + 4:site - start])
                if reg == 0 or (reg == 19 and (0xaa1303e0,) in args):  # mov x0, x19
                    initializers.add((target, address))
    if len(registrations) != 1:
        raise ValueError(f'{base}: could not identify a single donor metaclass constructor and size')
    constructor, registered_size = registrations.pop()
    if instance_bytes is not None and registered_size != instance_bytes:
        raise ValueError(f'{base}: donor registers {registered_size} bytes, public layout is {instance_bytes}')
    class_references = {address for target, address in initializers if target == constructor}
    if len(class_references) != 1:
        raise ValueError(f'{base}: expected one named metaclass passed to the constructor')
    fixups = donor.fixups()
    matched_starts = []
    for start, fixup in fixups.items():
        if not const['va'] <= start <= const['va'] + const['size'] - 8 * len(signatures):
            continue
        if fixup[1:] != signatures[0] or not all(fixups.get(start + i * 8, (None,))[1:] == sig
                                                  for i, sig in enumerate(signatures)):
            continue
        getter = fixups[start + 8 * getter_index][0]
        refs = scan(donor.read(getter, 16), getter)[1]
        if any(target in class_references for _, target, kind in refs if kind == 'add'):
            matched_starts.append(start)
    if len(matched_starts) != 1:
        raise ValueError(f'{family}: expected one registered {base} with the compiled ABI, found {len(matched_starts)}')
    vtable_slots = matched_starts[0]
    metaclass = next(iter(class_references))
    return dict(
        vtable=vtable_slots - 16,
        vtable_slots=vtable_slots,
        metaclass=metaclass,
        slots=[fixups[vtable_slots + i * 8][0] for i in range(len(signatures))],
    )
