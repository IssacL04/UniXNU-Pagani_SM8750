#!/usr/bin/env python3
"""Build and qualify the PKX110 button, touch and SSC motion HID archives."""
import argparse
import hashlib
import json
import os
import re
import shutil
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile

from iofamily_abi import match_donor, object_slots, match_user_client_dispatch
from fileset_emit import prelink_info
from kc_image import Image, scan
from kernel_target import KERNEL_CONFIG, OBJ_SUBDIR, TRIPLE, check_object

TREE = Path(__file__).resolve().parents[1]
FIXTURES = TREE / 'scripts/fixtures'
HID_REV = 'e31e90a24c27ad6cbe981650d12a1a4124065b03'
GRAPHICS_REV = '4d3fd008c80d1414c9da8f02ea67d534b47158c2'
DONOR_SHA256 = '557ccde6e0a233594a7328df5177a77c2976e23e4c5dbb6132829bc0ed50fb70'
HID_BASE_BYTES = 208
MOTION_CORE = ('SensorsPb', 'SensorsSsc', 'SensorsFixed', 'SensorsOrient', 'SensorsCore')
ELEMENT_SIZES = {'IOHIDElement': 32, 'IOHIDElementContainer': 24, 'IOHIDDeviceElementContainer': 32,
                 'IOHIDElementPrivate': 232, 'IOHIDEventQueue': 152, 'IOHIDReportElementQueue': 168}


def pinned_source(name, revision):
    source = TREE / 'refer' / name
    head = subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip()
    if head != revision:
        raise ValueError(f'{name}: expected {revision}, found {head}')
    subprocess.run(['git', '-C', source, 'diff', '--quiet', 'HEAD'], check=True)
    return source


def compile_hid(work, hid, graphics, inputs, device, sensors):
    xnu = TREE / '.cache/xnu-work'
    include = work / 'include'
    for name, path in {
        'IOKit/hid': hid / 'IOHIDFamily',
        'IOKit/IOReporter.h': xnu / 'iokit/IOKit/IOKernelReporters.h',
        'IOKit/hidsystem': hid / 'IOHIDSystem/IOKit/hidsystem',
        'IOKit/graphics': graphics / 'IOGraphicsFamily/IOKit/graphics',
        'DriverKit': xnu / 'iokit/DriverKit',
        'HIDDriverKit/IOReturn.h': xnu / 'iokit/IOKit/IOReturn.h',
        'HIDDriverKit/IOHIDDeviceTypes.h': hid / 'IOHIDFamily/IOHIDDeviceTypes.h',
    }.items():
        dest = include / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.symlink_to(path.resolve(strict=True))

    # Read the published scalar types before IIG gives KERNEL its interface-annotation meaning.
    types = work / 'iig-types.h'
    types.write_text('#define KERNEL 0\n#include <HIDDriverKit/IOHIDDeviceTypes.h>\n#undef KERNEL\n')
    sdk = os.environ.get('UNIXNU_SDKROOT')
    if not sdk:
        sdk = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
    sdk = Path(sdk)
    iig = ([Path(os.environ['XCTOOLCHAIN_PREFIX']) / 'bin/iig']
           if os.environ.get('XCTOOLCHAIN_PREFIX') else ['xcrun', 'iig'])
    xnu_headers = [xnu / folder for folder in ('libkern', 'pexpert', 'iokit', 'osfmk', 'bsd', 'EXTERNAL_HEADERS')]
    dispatch = []
    for name in ('IOHIDDevice', 'IOHIDInterface'):
        impl = work / (name + '.iig.cpp')
        subprocess.run([*iig, '--def', hid / 'HIDDriverKit' / (name + '.iig'), '--framework-name', 'HIDDriverKit',
                        '--header', include / 'HIDDriverKit' / (name + '.h'), '--impl', impl,
                        '--', '-include', types, '-I', include, *[f'-I{path}' for path in xnu_headers],
                        '-F', TREE / '.cache/fakeroot/System/Library/Frameworks', '-I', sdk / 'usr/include',
                        '-isysroot', sdk, '-x', 'c++', '-std=gnu++2b', '-D__IIG=1',
                        '-DDRIVERKIT_PRIVATE=1', '-DTARGET_OS_DRIVERKIT=1'], check=True)
        dispatch.append(impl)
    objdir = TREE / 'build/xnu/ios-obj' / OBJ_SUBDIR
    compile_command = runpy.run_path(str(TREE / 'scripts/build-arm-platform.py'))['compile_command']
    spi = TREE / 'drivers/QcomGeniSpi'
    system = hid / 'IOHIDSystem'
    parser_files = subprocess.check_output(['git', '-C', hid, 'ls-tree', '-r', '--name-only', 'HEAD',
                                            'IOHIDSystem/IOHIDDescriptorParser'], text=True).splitlines()
    parser_sources = [hid / name for name in parser_files if name.endswith('.c')]
    # IOHIDElement and IOHIDElementPrivate share one translation unit.
    elements = [hid / 'IOHIDFamily' / (name + '.cpp') for name in ELEMENT_SIZES if name != 'IOHIDElement']
    debug = hid / 'IOHIDFamily/IOHIDDebug.c'
    port = device / 'profiles/os/ios-18.7.11-22H384/patches/iohidfamily'
    # Use the kernel analytics API and the property set implemented by the mobile
    # interface. Patch disposable copies of the pinned public sources.
    ported = [work / (name + '.cpp') for name in ('IOHIDDevice', 'IOHIDInterface', 'IOHIDLibUserClient',
                                                  'IOHIDFamilyPrivate')]
    for source in ported:
        shutil.copyfile(hid / 'IOHIDFamily' / source.name, source)
    with (port / 'native-hid.patch').open('rb') as patch:
        subprocess.run(['patch', '-s', '-F', '0', '-p1'], cwd=work, stdin=patch, check=True)
    device_sources = [*ported, hid / 'IOHIDFamily/IOHIDEventSource.cpp']
    layout = work / 'hid-element-layout.h'
    layout.write_text(''.join(f'#include <IOKit/hid/{name}.h>\nstatic_assert(sizeof({name}) == {size});\n'
                              for name, size in {**ELEMENT_SIZES, 'IOHIDEventSource': 72}.items()))
    for recipe, sources in (
            (f'iokit/{KERNEL_CONFIG}/IOPlatformExpert.cpo.json',
             [inputs / 'PaganiButtons.cpp', inputs / 'PaganiTouch.cpp', inputs / 'PaganiGeniTouchController.cpp',
              sensors / 'PaganiMotionDevice.cpp', sensors / 'PaganiMotionSession.cpp', sensors / 'PaganiMotionHub.cpp', sensors / 'PaganiSensorFiles.cpp',
              FIXTURES / 'pagani-hid-abi.cpp',
              *elements, *dispatch, *device_sources]),
            (f'bsd/{KERNEL_CONFIG}/ah_core.o.json', [inputs / 'S3910.c', inputs / 'S3910Geni.c', spi / 'GeniSpi.c',
                                                *(sensors / (name + '.c') for name in (*MOTION_CORE, 'SensorsPack', 'SensorsRpc')), *parser_sources, debug])):
        record = json.loads((objdir / recipe).read_text().strip().rstrip(','))
        for source in sources:
            obj = work / (source.stem + '.o')
            cmd = compile_command(record, source, obj)
            if source.name in ('PaganiMotionHub.cpp', 'PaganiSensorFiles.cpp'):
                cmd.extend(['-I', TREE / 'drivers/PaganiAdsp'])
            if source.name == 'pagani-hid-abi.cpp':
                cmd.extend(['-include', layout])
            if source in device_sources or source.name == 'pagani-hid-abi.cpp':
                cmd.extend(['-include', port / 'IOHIDDeviceCompatibility.h', '-I', system])
            if source.name == 'IOHIDLibUserClient.cpp':
                cmd.extend(['-idirafter', xnu / 'osfmk'])
            if source.is_relative_to(hid) or source in dispatch or source in ported or source.name == 'pagani-hid-abi.cpp':
                cmd.extend(['-I', hid / 'IOHIDFamily', '-I', system / 'IOKit/hidsystem'])
            if source.name == 'IOHIDElementPrivate.cpp':
                # Published wire IDs from AppleHIDUsageTables.h, IOHIDFamily-1035.70.7.
                # The vendor table shipped by 2238.120.5 omits these declarations.
                cmd.extend(['-DkHIDPage_AppleVendor=0xff00', '-DkHIDUsage_AppleVendor_Message=0x23',
                            '-DkHIDUsage_AppleVendor_Payload=0x25'])
            subprocess.run([*cmd, '-I', include, '-I', inputs, '-I', spi, '-I', TREE / 'kits/Sm8750Platform',
                            '-I', device / 'package', '-idirafter', sdk / 'usr/include',
                            f'-ffile-prefix-map={work}=pagani-hid-generated', f'-DPAGANI_DONOR_HID_BYTES={HID_BASE_BYTES}'],
                           cwd=record['directory'], check=True)
            check_object(obj.read_bytes(), source.name)
    return [work / (source.stem + '.o') for source in [*parser_sources, debug, *elements, *dispatch, *device_sources]]


def donor_layout(donor, obj, name, size):
    slots = object_slots(obj, f'__ZTV{len(name)}{name}')
    getter, = [i for i, (symbol, _) in enumerate(slots) if symbol == f'__ZNK{len(name)}{name}12getMetaClassEv']
    match_donor(donor, [sig for _, sig in slots], getter, 'com.apple.iokit.IOHIDFamily', name, instance_bytes=size)
    return dict(instance_bytes=size, authenticated_slots=len(slots))


def link_definitions(output, *inputs):
    subprocess.run(['xcrun', 'ld', '-r', '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0',
                    '-o', output, *inputs], check=True)
    check_object(output.read_bytes(), output.name)
    return set(subprocess.check_output(['xcrun', 'nm', '-jgU', output], text=True).splitlines())


def qualify_hid_dispatch(work, archive, donor):
    action = 'OSAction_IOHIDDevice__CompleteReport'
    layout = donor_layout(donor, work / 'IOHIDDevice.iig.o', action, 32)
    # PaganiButtons inherits Dispatch from IOHIDDevice. Select the interface
    # entry as well so ld checks both generated implementations together.
    interface = '__ZN14IOHIDInterface8DispatchE5IORPC'
    definitions = link_definitions(work / 'driverkit-link.o', '-u', interface, work / 'PaganiButtons.o', archive)
    required = {interface, '__ZN11IOHIDDevice8DispatchE5IORPC', '__ZN11IOHIDDevice27CreateAction_CompleteReportEmPP8OSAction',
                f'__ZTV{len(action)}{action}'}
    if required - definitions:
        raise ValueError(f'incomplete native HID dispatch link: missing {sorted(required - definitions)}')
    return dict(action=action, **layout, linked_definitions=sorted(required))


def qualify_device(work, archive, donor):
    device = work / 'IOHIDDevice.o'
    classes = {}
    for name, obj, size in [('IOHIDDevice', device, HID_BASE_BYTES), ('IOHIDAsyncReportQueue', device, 96),
                            ('IOHIDEventSource', work / 'IOHIDEventSource.o', 72),
                            ('IOHIDInterface', work / 'IOHIDInterface.o', 264),
                            ('IOHIDLibUserClient', work / 'IOHIDLibUserClient.o', 416),
                            ('IOHIDOOBReportDescriptor', work / 'IOHIDLibUserClient.o', 256)]:
        classes[name] = donor_layout(donor, obj, name, size)
    # Link the same two consumers that pull in the base class in the actual kernel.
    consumers = [work / name for name in ('PaganiButtons.o', 'PaganiTouch.o', 'PaganiMotionDevice.o')]
    defined = link_definitions(work / 'device-link.o', *consumers, archive)
    undefined = subprocess.check_output(['xcrun', 'nm', '-ju', *consumers, work / 'IOHIDDevice.iig.o'], text=True)
    required = {name for name in undefined.splitlines() if re.match(r'^__Z(?:NK?|TV)11IOHIDDevice', name)}
    if not required or required - defined:
        raise ValueError(f'incomplete native HID device link: {sorted(required - defined)}')

    # Compare the expanded upstream policy (including the vendor pages) byte-for-byte
    # with the table in this fileset member's read-only data.
    policy = work / 'inductive-usages.bin'
    subprocess.run(['xcrun', 'segedit', work / 'pagani-hid-abi.o', '-extract', '__TEXT', '__hid_usages', policy], check=True)
    packed = policy.read_bytes()
    image = Image(donor)
    member = Image(donor, image.entries['com.apple.iokit.IOHIDFamily'][1])
    const, = [s for s in member.sections if (s['segment'], s['name']) == ('__TEXT', '__const')]
    if len(packed) != 48 or member.read(const['va'], const['size']).count(packed) != 1:
        raise ValueError('inductive HID usage table differs from 22H384')
    # The kernel-to-user report path must resolve through the actual queue and client.
    delivery = '__ZN18IOHIDLibUserClient14processElementEP18_IOHIDElementValueP23IOHIDReportElementQueue'
    if delivery not in defined:
        raise ValueError('native element queue did not pull in the HID library user client')
    selectors = match_user_client_dispatch(member, image.fixups(), work / 'IOHIDLibUserClient.o',
                                           '__ZN18IOHIDLibUserClient8sMethodsE', 19)
    return dict(classes=classes, resolved_device_symbols=sorted(required), inductive_usage_ranges=8,
                user_client_dispatch_entries=selectors)


def archive_reports(work, objects, donor):
    archive = work / 'libIOHIDReportSupport.a'
    subprocess.run(['xcrun', 'ar', 'rcs', archive, *objects], env=dict(os.environ, ZERO_AR_DATE='1'), check=True)
    # Start at the factory used by IOHIDDevice and let ld extract members by reference.
    linked = work / 'element-report-link.o'
    factory = '__ZN27IOHIDDeviceElementContainer14withDescriptorEPvyP11IOHIDDevice'
    definitions = link_definitions(linked, '-u', factory, archive)
    imports = subprocess.check_output(['xcrun', 'nm', '-ju', linked], text=True).splitlines()
    parser_calls = {name for name in subprocess.check_output(
        ['xcrun', 'nm', '-ju', work / 'IOHIDElementContainer.o'], text=True).splitlines() if name.startswith('_HID')}
    required = {factory, '__HIDLogCategory', *parser_calls, *(f'__ZTV{len(name)}{name}' for name in ELEMENT_SIZES)}
    family_imports = sorted(name for name in imports if 'HID' in name or 'IOHIKeyboard' in name or 'IOHIPointing' in name)
    pm_calls = {'__ZN9IOService15getPMRootDomainEv', '__ZN14IOPMrootDomain17requestUserActiveEP9IOServicePKc'}
    if pm_calls - set(imports):
        raise ValueError('mobile HID activity did not link to the XNU power management root domain')
    if not parser_calls or required - definitions or family_imports:
        raise ValueError(f'incomplete HID report link: missing {sorted(required - definitions)}, imports {family_imports}')
    layouts = {}
    for name, size in ELEMENT_SIZES.items():
        obj = work / (('IOHIDElementPrivate' if name == 'IOHIDElement' else name) + '.o')
        layouts[name] = donor_layout(donor, obj, name, size)
    return archive, dict(members=[obj.name for obj in objects], element_classes=layouts,
                         driverkit=qualify_hid_dispatch(work, archive, donor), device=qualify_device(work, archive, donor),
                         resolved_parser_calls=sorted(parser_calls), remaining_family_imports=family_imports,
                         sha256=hashlib.sha256(archive.read_bytes()).hexdigest())


def check_reports(work, hid, device, inputs, sensors, adsp):
    system = hid / 'IOHIDSystem'
    binary = work / 'hid-reports'
    # The archive build puts Darwin as/ld first on PATH even on Linux. Use the host toolchain throughout.
    host_env = dict(os.environ, PATH=os.defpath)
    host_env.pop('SDKROOT', None)
    host_env.pop('CCC_OVERRIDE_OPTIONS', None)
    # RTKIT selects the parser's portable scalar types. Its userspace allocator uses calloc/free.
    # Link the portable parser with the unmodified collection-dispatch methods
    # from the same pinned release. The fixture supplies in-memory IOKit objects.
    driver = (hid / 'IOHIDFamily/IOHIDEventDriver.cpp').read_text()
    methods = []
    for method in ('getButtonStateFromElements', 'createDigitizerTransducerEventForReport', 'handleDigitizerCollectionReport'):
        body, = re.findall(r'^[\w* ]+IOHIDEventDriver::' + method + r'\([^\n]*\)\s*\{[\s\S]*?^\}', driver, re.M)
        methods.append(body)
    (work / 'digitizer-methods.inc').write_text('\n'.join(methods) + '\n')
    parser_objects = work / 'host-parser'
    parser_objects.mkdir()
    flags = ['-Wno-multichar', '-DRTKIT=1', '-D__unused=__attribute__((unused))',
             '-I', hid / 'IOHIDFamily', '-I', system / 'IOKit/hidsystem', '-I', inputs, '-I', device / 'package']
    sources = [*sorted((system / 'IOHIDDescriptorParser').glob('*.c')), inputs / 'S3910.c', FIXTURES / 'pagani-hid-reports.c']
    subprocess.run(['/usr/bin/cc', '-std=gnu11', *flags, '-include', 'string.h', '-c', *sources], cwd=parser_objects, env=host_env, check=True)
    subprocess.run(['/usr/bin/c++', '-std=c++17', *flags, '-I', work, FIXTURES / 'pagani-hid-digitizer.cpp',
                    *[parser_objects / (src.stem + '.o') for src in sources], '-o', binary], env=host_env, check=True)
    subprocess.run([binary], check=True)

    # Exercise the production sensor device with the same release's descriptor
    # parser, fixed-point scaler and three motion report handlers.
    elements = (hid / 'IOHIDFamily/IOHIDElementPrivate.cpp').read_text()
    scaler, = re.findall(r'^IOFixed IOHIDElementPrivate::getScaledFixedValue\(IOHIDValueScaleType type\)\s*\{[\s\S]*?^\}', elements, re.M)
    handlers = [scaler]
    for name in ('Accel', 'Gyro', 'Compass'):
        body, = re.findall(r'^void IOHIDEventDriver::handle' + name + r'Report\([^\n]*\)\s*\{[\s\S]*?^\}', driver, re.M)
        handlers.append(body)
    (work / 'motion-methods.inc').write_text('\n'.join(handlers) + '\n')
    includes = work / 'motion-host'
    (includes / 'IOKit/hid').mkdir(parents=True)
    (includes / 'IOKit/hid/IOHIDDevice.h').touch()
    for header in ('IOKit/IOBufferMemoryDescriptor.h', 'IOKit/IOWorkLoop.h', 'kern/clock.h',
                   'kern/thread.h', 'pexpert/pexpert.h'):
        path = includes / header
        path.parent.mkdir(exist_ok=True)
        path.touch()
    core_sources = [sensors / (name + '.c') for name in MOTION_CORE]
    subprocess.run(['/usr/bin/cc', '-std=c11', '-c', *core_sources], cwd=parser_objects, env=host_env, check=True)
    motion = work / 'motion-reports'
    subprocess.run(['/usr/bin/c++', '-std=c++20', *flags, '-I', includes, '-I', work, '-I', sensors, '-I', adsp,
                    FIXTURES / 'pagani-hid-motion.cpp', *[parser_objects / (name + '.o') for name in MOTION_CORE],
                    *[parser_objects / (src.stem + '.o') for src in sources if src.parent.name == 'IOHIDDescriptorParser'],
                    '-o', motion], env=host_env, check=True)
    subprocess.run([motion], check=True)

    methods = []
    for filename, names in [('IOHIDDevice.cpp', ['IOHIDDevice::handleOpen', 'IOHIDDevice::handleClose',
                                                 'IOHIDDevice::handleIsOpen']),
                            ('IOHIDFamilyPrivate.cpp', ['IOHIDSystemActivityTickle'])]:
        source = (work / filename).read_text()
        for name in names:
            body, = re.findall(r'^(?:bool|void) ' + name + r'\([^\n]+\)[^\n]*\n\{[\s\S]*?^\}', source, re.M)
            methods.append(body)
    (work / 'hid-ownership-methods.inc').write_text('\n'.join(methods) + '\n')
    ownership = work / 'hid-ownership'
    subprocess.run(['/usr/bin/c++', '-std=c++17', '-D__unused=__attribute__((unused))', '-I', work,
                    FIXTURES / 'pagani-hid-ownership.cpp', '-o', ownership], env=host_env, check=True)
    subprocess.run([ownership], check=True)


def check_touch_transport(work, inputs, device):
    spi = TREE / 'drivers/QcomGeniSpi'
    env = dict(os.environ, PATH=os.defpath)
    env.pop('SDKROOT', None)
    env.pop('CCC_OVERRIDE_OPTIONS', None)
    flags = ['-Wall', '-Wextra', '-Werror', '-I', spi]
    objects = []
    for source in (inputs / 'S3910.c', inputs / 'S3910Geni.c', spi / 'GeniSpi.c'):
        obj = work / ('host-' + source.stem + '.o')
        subprocess.run(['/usr/bin/cc', '-std=c11', *flags, '-c', source, '-o', obj], env=env, check=True)
        objects.append(obj)
    binary = work / 'touch-spi'
    subprocess.run(['/usr/bin/c++', '-std=c++17', *flags, inputs / 'Test/s3910-geni.cpp', *objects, '-o', binary],
                   env=env, check=True)
    subprocess.run([binary], check=True)

    # Compile the production provider against a host IOKit/MMIO model. Leave the
    # real GENI operations, mapping calls, open/close and panel sequencing in place.
    host = work / 'provider-host'
    host.mkdir()
    for name in ('PaganiGeniTouchController.cpp', 'TouchDma.h'):
        (host / name).write_bytes((inputs / name).read_bytes())
    for name in ('Mapping.h', 'TouchDmaCache.h', 'Rpmh.h', 'IOKit/IOBufferMemoryDescriptor.h',
                 'IOKit/IOMapper.h', 'IOKit/IOService.h', 'libkern/c++/OSData.h'):
        header = host / name
        header.parent.mkdir(exist_ok=True, parents=True)
        header.touch()
    controller = work / 'touch-controller'
    subprocess.run(['/usr/bin/c++', '-std=c++17', *flags, '-I', host, '-I', inputs, '-I', device / 'package',
                    inputs / 'Test/geni-controller.cpp', objects[-1], '-o', controller], env=env, check=True)
    for case in ('clean', 'recovered', 'busy', 'reset', 'unmap'):
        subprocess.run([controller, case], check=True)


def check_wiring(dtb, device):
    from unixnu.devicetree import read_fdt, registers
    root = read_fdt(dtb.read_bytes())
    nodes = list(root.walk())
    keys = {n.scalar('linux,code'): n for n in nodes if n.enabled() and 'linux,code' in n.properties}
    power, volume_up, volume_down, plus = (keys[code] for code in (116, 115, 114, 735))
    power_irq = power.cells('interrupts')
    up_irq = volume_up.cells('interrupts')
    if volume_up.parent is not power.parent or power_irq[:2] != up_irq[:2]:
        raise ValueError('power and volume-up must share the PON peripheral')
    handles = {n.scalar('phandle'): n for n in nodes if 'phandle' in n.properties}
    gpio_handle, pin, polarity = volume_down.cells('gpios')
    plus_handle, plus_pin, plus_polarity = plus.cells('gpios')
    bank, tlmm = handles[gpio_handle], handles[plus_handle]
    if ('qcom,pm8550-gpio' not in bank.strings('compatible') or 'qcom,sun-tlmm' not in tlmm.strings('compatible')
            or polarity != 1 or plus_polarity != 1):
        raise ValueError('expected active-low PM8550 and TLMM button inputs')
    controller = bank.parent.parent
    if controller is not power.parent.parent.parent:
        raise ValueError('button PMICs must share the SPMI arbiter')
    regions = dict(zip(controller.strings('reg-names'), registers(controller), strict=True))
    gpio_ppid = (bank.parent.cells('reg')[0] << 8) | ((bank.cells('reg')[0] >> 8) + pin - 1)
    checks = {
        'PAGANI_SPMI_CORE': regions['core'][0], 'PAGANI_SPMI_CNFG': regions['cnfg'][0],
        'PAGANI_SPMI_OBS': regions['obsrvr'][0], 'PAGANI_SPMI_EE': controller.scalar('qcom,ee'),
        'PAGANI_PON_PPID': power_irq[0] << 8 | power_irq[1], 'PAGANI_GPIO_PPID': gpio_ppid,
        'PAGANI_PON_POWER': 1 << power_irq[2], 'PAGANI_PON_VOLUME_UP': 1 << up_irq[2],
        'PAGANI_PLUS_KEY_GPIO': plus_pin,
    }
    touch, = (node for node in nodes if node.enabled() and 'compatible' in node.properties and
              'synaptics,tcm-spi-hbp' in node.strings('compatible') and node.strings('chip-name') == ['S3910'])
    se, wrapper = touch.parent, touch.parent.parent
    smmu_handle, sid, mask = wrapper.cells('iommus')
    irq_handle, irq_pin, _ = touch.cells('synaptics,irq-gpio')
    reset_handle, reset_pin, _ = touch.cells('synaptics,reset-gpio')
    if (not se.enabled() or not wrapper.enabled() or 'qcom,spi-geni' not in se.strings('compatible') or
            'qcom,geni-se-qup' not in wrapper.strings('compatible') or mask or
            irq_handle != reset_handle or handles[irq_handle] is not tlmm or
            touch.scalar('synaptics,irq-on-state') or touch.scalar('synaptics,spi-mode') or
            touch.scalar('reg') or touch.cells('interrupts')[0] != irq_pin):
        raise ValueError('expected PKX110 HBP on GENI mode 0, CS0 with active-low ATTN and an exact stream ID')
    voltage = {}
    for rail in ('vdd', 'vcc'):
        regulator = handles[touch.scalar(rail + '-supply')]
        uv = regulator.scalar('regulator-min-microvolt')
        if uv % 1000 or uv != regulator.scalar('regulator-max-microvolt'):
            raise ValueError(f'expected fixed {rail} voltage')
        voltage['PAGANI_TOUCH_' + rail.upper() + '_MV'] = uv // 1000
    smmu, = registers(handles[smmu_handle])
    iova, aperture = wrapper.cells('qcom,iommu-geometry')
    touch_checks = {'PAGANI_TOUCH_SE': registers(se)[0][0], 'PAGANI_TOUCH_WRAPPER': registers(wrapper)[0][0],
                    'PAGANI_TOUCH_IOVA_BASE': iova, 'PAGANI_TOUCH_IOVA_BYTES': aperture,
                    'PAGANI_TOUCH_SMMU': smmu[0], 'PAGANI_TOUCH_SMMU_SIZE': smmu[1], 'PAGANI_TOUCH_SMMU_SID': sid,
                    'PAGANI_TOUCH_HZ': touch.scalar('spi-max-frequency'), 'PAGANI_TOUCH_RESET': reset_pin,
                    'PAGANI_TOUCH_ATTN': irq_pin, 'PAGANI_TOUCH_RESET_MS': touch.scalar('synaptics,reset-active-ms'),
                    'PAGANI_TOUCH_POWER_MS': touch.scalar('synaptics,power-delay-ms'), **voltage}
    code = '#include "PaganiPeripherals.h"\n' + ''.join(
        f'_Static_assert({key} == {value}, "{key}");\n' for key, value in {**checks, **touch_checks}.items())
    subprocess.run(['/usr/bin/cc', '-std=c11', '-fsyntax-only', '-x', 'c', '-I', device / 'package', '-'],
                   input=code, text=True, check=True)
    touch_checks['shared_engines'] = [
        {'name': child.name, 'base': registers(child)[0][0]}
        for child in wrapper.children if child.enabled() and 'reg' in child.properties]
    return checks, touch_checks


PAGANI_HID_START_SOURCE = '''// SPDX-License-Identifier: BSD-2-Clause-Patent
#include <IOKit/IOLib.h>
#include <IOKit/IOMapper.h>
#include <IOKit/IOPlatformExpert.h>
#include <IOKit/IOService.h>
#include <kern/debug.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSIterator.h>
#include <libkern/c++/OSMetaClass.h>
#include <libkern/c++/OSSymbol.h>
#include <mach/kmod.h>

extern "C" {
extern kmod_info_t g_kernel_kmod_info;
kern_return_t OSKextLoadKextWithIdentifier(const char *);
volatile uint32_t pagani_hid_registered = 0;

void pagani_buttons_static_init(void) __asm__("__GLOBAL__sub_I_PaganiButtons.cpp");
void pagani_touch_static_init(void) __asm__("__GLOBAL__sub_I_PaganiTouch.cpp");
void pagani_geni_touch_static_init(void) __asm__("__GLOBAL__sub_I_PaganiGeniTouchController.cpp");
void pagani_motion_static_init(void) __asm__("__GLOBAL__sub_I_PaganiMotionDevice.cpp");

__attribute__((weak)) void pagani_buttons_static_init(void) {}
__attribute__((weak)) void pagani_touch_static_init(void) {}
__attribute__((weak)) void pagani_geni_touch_static_init(void) {}
__attribute__((weak)) void pagani_motion_static_init(void) {}

void pagani_hid_start(void);
}

extern "C" void pagani_hid_start(void) {
    kern_return_t status = OSKextLoadKextWithIdentifier("com.apple.iokit.IOHIDFamily");
    if (status != KERN_SUCCESS) {
        panic("PaganiHID: com.apple.iokit.IOHIDFamily load failed: %d", status);
    }
    const OSSymbol *hidName = OSSymbol::withCStringNoCopy("IOHIDDevice");
    const OSMetaClass *hidMeta = hidName ? OSMetaClass::getMetaClassWithName(hidName) : nullptr;
    if (hidName) {
        hidName->release();
    }
    if (!hidMeta || hidMeta->getClassSize() != PAGANI_DONOR_HID_BYTES) {
        panic("PaganiHID: donor IOHIDDevice metaclass mismatch (%u)",
              hidMeta ? hidMeta->getClassSize() : 0u);
    }
    void *handle = OSMetaClass::preModLoad(g_kernel_kmod_info.name);
    if (!handle) {
        panic("PaganiHID: OSMetaClass::preModLoad failed");
    }
    pagani_buttons_static_init();
    pagani_touch_static_init();
    pagani_geni_touch_static_init();
    pagani_motion_static_init();
    status = OSMetaClass::postModLoad(handle);
    if (status != KERN_SUCCESS) {
        panic("PaganiHID: OSMetaClass::postModLoad failed: %d", status);
    }
    pagani_hid_registered = 1;
    if (IOService *platform = IOService::getPlatform()) {
        platform->registerService();
    }
    if (OSDictionary *matching = IOService::serviceMatching("IOMapper")) {
        if (OSIterator *iter = IOService::getMatchingServices(matching)) {
            while (OSObject *obj = iter->getNextObject()) {
                if (IOService *mapper = OSDynamicCast(IOService, obj)) {
                    mapper->registerService();
                }
            }
            iter->release();
        }
        matching->release();
    }
    IOLog("PaganiHID: registered native HID subclasses against donor IOHIDFamily\\n");
}
'''


def section_bytes(path, segment_name, section_name):
    raw = path.read_bytes()
    cursor = 32
    for _ in range(struct.unpack_from('<I', raw, 16)[0]):
        cmd, size = struct.unpack_from('<II', raw, cursor)
        if cmd == 0x19:
            for index in range(struct.unpack_from('<I', raw, cursor + 64)[0]):
                sec = cursor + 72 + index * 80
                sec_name = raw[sec:sec + 16].split(b'\0', 1)[0].decode()
                seg_name = raw[sec + 16:sec + 32].split(b'\0', 1)[0].decode()
                if (seg_name, sec_name) == (segment_name, section_name):
                    _, sec_size, fileoff = struct.unpack_from('<QQI', raw, sec + 32)
                    return raw[fileoff:fileoff + sec_size]
        cursor += size
    return None


def make_late_object(obj, source_filename):
    llvm_objcopy = shutil.which('llvm-objcopy')
    tool = [llvm_objcopy] if llvm_objcopy else ['xcrun', 'llvm-objcopy']
    late = obj.with_suffix('.late.o')
    init_symbol = f'__GLOBAL__sub_I_{source_filename}'
    subprocess.run([*tool, '--remove-section=__DATA,__mod_init_func',
                    f'--globalize-symbol={init_symbol}', str(obj), str(late)], check=True)
    if section_bytes(late, '__DATA', '__mod_init_func') is not None:
        raise ValueError(f'{late.name} still contains __DATA,__mod_init_func')
    if section_bytes(obj, '__TEXT', '__text') != section_bytes(late, '__TEXT', '__text'):
        raise ValueError(f'{late.name} modified compiled __text instructions')
    check_object(late.read_bytes(), late.name)
    nm_tool = ['llvm-nm', '-jgU'] if shutil.which('llvm-nm') else ['xcrun', 'nm', '-jgU']
    exported = set(subprocess.check_output([*nm_tool, str(late)], text=True).splitlines())
    if init_symbol not in exported:
        raise ValueError(f'{late.name} did not globalize {init_symbol}')
    return late


def locate_donor_hid_ctor_dtor(donor, donor_hid):
    image = Image(donor)
    hid_member = Image(donor, image.entries['com.apple.iokit.IOHIDFamily'][1])
    kern_member = Image(donor, image.entries['com.apple.kernel'][1])
    hid_exec = [(s['va'], s['va'] + s['size']) for s in hid_member.segments if s['name'] == '__TEXT_EXEC' and s['size']]
    kern_exec = [(s['va'], s['va'] + s['size']) for s in kern_member.segments if s['name'] == '__TEXT_EXEC' and s['size']]

    def in_ranges(va, spans):
        return any(b <= va < e for b, e in spans)

    d1 = donor_hid['slots'][0]
    d2 = d1 - 8
    d2_bti, d2_branch = struct.unpack('<2I', image.read(d2, 8))
    if d2_bti != 0xd503245f or (d2_branch & 0xfc000000) != 0x14000000:
        raise ValueError(f'Unexpected donor IOHIDDevice::~IOHIDDevice() stub at {d2:#x}')
    imm = d2_branch & 0x3ffffff
    if imm & (1 << 25):
        imm -= 1 << 26
    d2_target = d2 + 4 + imm * 4
    if not in_ranges(d2_target, kern_exec):
        raise ValueError(f'Donor IOHIDDevice::~IOHIDDevice() target {d2_target:#x} is outside com.apple.kernel')

    starts = hid_member.function_starts()
    text_end = max(e for _, e in hid_exec)
    vtable = donor_hid['vtable']
    ctors = []
    for start, end in zip(starts, starts[1:] + [text_end]):
        code = image.read(start, end - start)
        if not (32 <= len(code) <= 80):
            continue
        calls, refs, _ = scan(code, start)
        if len(calls) != 1 or not calls[0][2] or not in_ranges(calls[0][1], kern_exec):
            continue
        if len(refs) != 1 or refs[0][2] != 'add' or refs[0][1] != vtable:
            continue
        words = struct.unpack(f'<{len(code) // 4}I', code)
        if 0xf2f9b431 in words and 0xdac10a30 in words:
            ctors.append(start)
    if len(ctors) != 1:
        raise ValueError(f'Expected one donor IOHIDDevice::IOHIDDevice(const OSMetaClass*) constructor, found {len(ctors)}')
    return ctors[0], d2, hid_exec, kern_exec


def build_donor_hid_bindings(work, donor, donor_hid, hid_slots, consumers):
    ctor, dtor, hid_exec, kern_exec = locate_donor_hid_ctor_dtor(donor, donor_hid)
    method_targets = {
        '__ZN11IOHIDDeviceC2EPK11OSMetaClass': ctor,
        '__ZN11IOHIDDeviceD2Ev': dtor,
    }
    for index, (symbol, _) in enumerate(hid_slots):
        if '11IOHIDDevice' in symbol:
            target = donor_hid['slots'][index]
            if symbol in method_targets and method_targets[symbol] != target:
                raise ValueError(f'Conflicting donor target for {symbol}')
            method_targets[symbol] = target

    nm_tool = ['llvm-nm', '-ju'] if shutil.which('llvm-nm') else ['xcrun', 'nm', '-ju']
    undefined = set()
    for consumer in consumers:
        for line in subprocess.check_output([*nm_tool, str(consumer)], text=True).splitlines():
            sym = line.strip()
            if '11IOHIDDevice' in sym and not sym.startswith('l'):
                undefined.add(sym)

    data_symbols = {
        '__ZN11IOHIDDevice10gMetaClassE': donor_hid['metaclass'],
        '__ZTV11IOHIDDevice': donor_hid['vtable'],
    }
    native_aliases = {}
    original_stubs = {}
    for sym in sorted(undefined):
        if sym in data_symbols:
            continue
        if sym not in method_targets:
            raise ValueError(f'Unbound IOHIDDevice import from native HID drivers: {sym}')
        target = method_targets[sym]
        if any(b <= target < e for b, e in hid_exec):
            original_stubs[sym] = target
        elif sym == '__ZN11IOHIDDevice12didTerminateEP9IOServicejPb' and any(b <= target < e for b, e in kern_exec):
            native_aliases[sym] = '__ZN9IOService12didTerminateEPS_jPb'
        else:
            raise ValueError(f'Unexpected donor IOHIDDevice target for {sym}: {target:#x}')

    text_lines = ['.text', '.p2align 2']
    addr_lines = []
    for sym, alias in sorted(native_aliases.items()):
        text_lines.extend([f'.globl {sym}', f'{sym}:', '\tbti c', f'\tb {alias}'])
    for sym, target in sorted(original_stubs.items()):
        addr_lines.extend([f'.globl {sym}.original', f'.set {sym}.original, {target:#x}'])
        text_lines.extend([f'.globl {sym}', f'{sym}:', '\tbti c', f'\tb {sym}.original'])
    for sym, target in sorted(data_symbols.items()):
        addr_lines.extend([f'.globl {sym}', f'.set {sym}, {target:#x}'])

    bindings_asm = work / 'hid-donor-bindings.S'
    addresses_asm = work / 'hid-donor-addresses.S'
    bindings_asm.write_text('\n'.join(text_lines) + '\n')
    addresses_asm.write_text('\n'.join(addr_lines) + '\n')

    objdir = TREE / 'build/xnu/ios-obj' / OBJ_SUBDIR
    record = json.loads((objdir / f'iokit/{KERNEL_CONFIG}/IOPlatformExpert.cpo.json').read_text().strip().rstrip(','))
    compile_command = runpy.run_path(str(TREE / 'scripts/build-arm-platform.py'))['compile_command']
    clang = record['arguments'][0]
    bindings_obj = work / 'hid-donor-bindings.o'
    addresses_obj = work / 'hid-donor-addresses.o'
    for asm, obj in ((bindings_asm, bindings_obj), (addresses_asm, addresses_obj)):
        subprocess.run([clang, '-target', TRIPLE, '-mkernel', '-miphoneos-version-min=18.0', '-c', str(asm), '-o', str(obj)],
                       cwd=record['directory'], check=True)
        check_object(obj.read_bytes(), obj.name)

    start_src = work / 'PaganiHidStart.cpp'
    start_obj = work / 'PaganiHidStart.o'
    start_src.write_text(PAGANI_HID_START_SOURCE)
    start_cmd = compile_command(record, start_src, start_obj)
    subprocess.run([*start_cmd, f'-DPAGANI_DONOR_HID_BYTES={HID_BASE_BYTES}'],
                   cwd=record['directory'], check=True)
    check_object(start_obj.read_bytes(), start_obj.name)

    bindings_archive = work / 'libPaganiHidBindings.a'
    subprocess.run(['xcrun', 'ar', 'rcs', str(bindings_archive),
                    str(bindings_obj), str(addresses_obj), str(start_obj)],
                   check=True, env=dict(os.environ, ZERO_AR_DATE='1'))

    # Verify all IOHIDDevice references resolve cleanly with zero N_SECT HID base metaclasses.
    check_link = work / 'donor-hid-link.o'
    subprocess.run(['xcrun', 'ld', '-r', '-arch', 'arm64e', '-platform_version', 'ios', '18.0', '18.0',
                    '-o', str(check_link), *map(str, consumers), str(bindings_obj), str(addresses_obj), str(start_obj)],
                   check=True)
    check_object(check_link.read_bytes(), check_link.name)
    remaining = {line.strip() for line in subprocess.check_output([*nm_tool, str(check_link)], text=True).splitlines()
                 if '11IOHIDDevice' in line and not line.strip().startswith('l')}
    if remaining:
        raise ValueError(f'Unresolved IOHIDDevice references after donor binding: {sorted(remaining)}')
    nm_m = ['llvm-nm', '-m'] if shutil.which('llvm-nm') else ['xcrun', 'nm', '-m']
    listing = subprocess.check_output([*nm_m, str(bindings_archive)], text=True)
    for forbidden in ('__ZN11IOHIDDevice10gMetaClassE', '__ZN14IOHIDInterface10gMetaClassE'):
        if re.search(r'\(__\w+,[^)]+\)[^\n]*\b' + re.escape(forbidden) + r'\b', listing):
            raise ValueError(f'{bindings_archive.name} defines {forbidden} in a native section')

    return bindings_archive, dict(
        archive_sha256=hashlib.sha256(bindings_archive.read_bytes()).hexdigest(),
        donor_metaclass=hex(donor_hid['metaclass']),
        donor_vtable=hex(donor_hid['vtable']),
        donor_vtable_slots=hex(donor_hid['vtable_slots']),
        donor_ctor=hex(ctor),
        donor_dtor=hex(dtor),
        original_stub_count=len(original_stubs),
        native_aliases=native_aliases,
        data_symbols={k: hex(v) for k, v in data_symbols.items()},
        late_initializers=[
            '__GLOBAL__sub_I_PaganiButtons.cpp',
            '__GLOBAL__sub_I_PaganiTouch.cpp',
            '__GLOBAL__sub_I_PaganiGeniTouchController.cpp',
            '__GLOBAL__sub_I_PaganiMotionDevice.cpp',
        ],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernelcache', type=Path, required=True)
    parser.add_argument('--dtb', type=Path, help='override the captured PKX110 FDT (defaults to device/sysinfo/live.dtb when present)')
    parser.add_argument('--device', type=Path, default=os.environ.get('UNIXNU_DEVICE'),
                        required='UNIXNU_DEVICE' not in os.environ)
    args = parser.parse_args()
    if TRIPLE != 'arm64e-apple-ios18.0':
        parser.error('select the 22H384 arm64e profile')
    build = TREE / 'build/hid-abi'
    build.mkdir(parents=True, exist_ok=True)
    report = build / 'hid-abi.json'
    report.unlink(missing_ok=True)
    donor = args.kernelcache.read_bytes()
    if hashlib.sha256(donor).hexdigest() != DONOR_SHA256:
        parser.error('expected the decompressed n841ap 22H384 kernelcache')
    device = args.device.resolve()
    captured = args.dtb if args.dtb is not None else device / 'sysinfo/live.dtb'
    wiring = check_wiring(captured, device) if args.dtb is not None or captured.exists() else None
    inputs = TREE / 'drivers/PaganiInput'
    sensors = TREE / 'drivers/PaganiSensors'
    hid = pinned_source('IOHIDFamily', HID_REV)
    graphics = pinned_source('IOGraphics', GRAPHICS_REV)
    with tempfile.TemporaryDirectory(dir=build) as folder:
        work = Path(folder)
        report_objects = compile_hid(work, hid, graphics, inputs, device, sensors)
        report_archive, report_support = archive_reports(work, report_objects, donor)
        obj = work / 'PaganiButtons.o'
        slots = object_slots(obj, '__ZTV13PaganiButtons')
        probe = object_slots(work / 'pagani-hid-abi.o', '__ZTV17PaganiHidAbiProbe')
        touch = object_slots(work / 'PaganiTouch.o', '__ZTV11PaganiTouch')
        motion = object_slots(work / 'PaganiMotionDevice.o', '__ZTV18PaganiMotionDevice')
        if (len(slots) != 207 or [sig for _, sig in slots] != [sig for _, sig in touch] or any(sig[0] != 1 for _, sig in slots)
                or [sig for _, sig in slots] != [sig for _, sig in probe]
                or [sig for _, sig in slots] != [sig for _, sig in motion]):
            raise ValueError('expected 207 authenticated IOHIDDevice slots')
        getter, = [i for i, (name, _) in enumerate(slots) if name == '__ZNK13PaganiButtons12getMetaClassEv']
        donor_hid = match_donor(donor, [sig for _, sig in slots], getter, 'com.apple.iokit.IOHIDFamily', 'IOHIDDevice',
                                instance_bytes=HID_BASE_BYTES)
        hid_device_slots = object_slots(work / 'IOHIDDevice.o', '__ZTV11IOHIDDevice')
        if [sig for _, sig in hid_device_slots] != [sig for _, sig in slots]:
            raise ValueError('IOHIDDevice vtable authentication signatures differ from subclasses')
        buttons_late = make_late_object(obj, 'PaganiButtons.cpp')
        touch_late = make_late_object(work / 'PaganiTouch.o', 'PaganiTouch.cpp')
        geni_touch_late = make_late_object(work / 'PaganiGeniTouchController.o', 'PaganiGeniTouchController.cpp')
        motion_late = make_late_object(work / 'PaganiMotionDevice.o', 'PaganiMotionDevice.cpp')
        bindings_archive, donor_bindings = build_donor_hid_bindings(
            work, donor, donor_hid, hid_device_slots, [buttons_late, touch_late, motion_late])
        _, metadata = prelink_info(Image(donor))
        driver, = (d for d in metadata['_PrelinkInfoDictionary'] if d['CFBundleIdentifier'] == 'com.apple.iokit.IOHIDEventDriver')
        keyboard = driver['IOKitPersonalities']['HID Keyboard Driver']
        if (keyboard['IOProviderClass'] != 'IOHIDInterface' or keyboard['IOClass'] != 'IOHIDEventDriver' or
                keyboard['CFBundleIdentifier'] != 'com.apple.iokit.IOHIDFamily' or
                {'DeviceUsagePage': 1, 'DeviceUsage': 6} not in keyboard['DeviceUsagePairs'] or
                keyboard['HIDDefaultBehavior'] != ''):
            raise ValueError('donor keyboard personality does not match the physical key descriptor')
        multitouch, = (d for d in metadata['_PrelinkInfoDictionary']
                       if d['CFBundleIdentifier'] == 'com.apple.driver.AppleMultitouchDriver')
        screen, = (p for p in multitouch['IOKitPersonalities'].values()
                   if p.get('IOProviderClass') == 'IOHIDInterface' and
                   {'DeviceUsagePage': 13, 'DeviceUsage': 4} in p.get('DeviceUsagePairs', []))
        sensor_driver, = (p for k in metadata['_PrelinkInfoDictionary'] for p in k.get('IOKitPersonalities', {}).values()
                          if p.get('IOProviderClass') == 'IOHIDInterface' and p.get('IOClass') == 'IOHIDEventDriver'
                          and p.get('CFBundleIdentifier') == 'com.apple.iokit.IOHIDFamily'
                          and {'DeviceUsagePage': 32, 'DeviceUsage': 0x73} in p.get('DeviceUsagePairs', []))
        sensor_matches = [usage for usage in (0x73, 0x76, 0x83)
                          if {'DeviceUsagePage': 32, 'DeviceUsage': usage} in sensor_driver['DeviceUsagePairs']]
        check_reports(work, hid, device, inputs, sensors, TREE / 'drivers/PaganiAdsp')
        check_touch_transport(work, inputs, device)
        motion_archive = work / 'libPaganiMotion.a'
        motion_objects = [motion_late, *(work / (name + '.o') for name in ('PaganiMotionSession', *MOTION_CORE))]
        subprocess.run(['xcrun', 'ar', 'rcs', motion_archive, *motion_objects], check=True, env=dict(os.environ, ZERO_AR_DATE='1'))
        hub_archive = work / 'libPaganiMotionHub.a'
        hub_obj = work / 'PaganiMotionHub.o'
        rpc_objects = [work / (name + '.o') for name in ('PaganiSensorFiles', 'SensorsPack', 'SensorsRpc')]
        subprocess.run(['xcrun', 'ar', 'rcs', hub_archive, hub_obj, *rpc_objects], check=True, env=dict(os.environ, ZERO_AR_DATE='1'))
        imports = set(subprocess.check_output(['xcrun', 'nm', '-uj', hub_obj], text=True).splitlines())
        expected = {'_pagani_adsp_qrtr_group_' + name for name in ('open', 'poll', 'send', 'close')}
        if {name for name in imports if name.startswith('_pagani_adsp_')} != expected:
            raise ValueError('motion hub lacks its native QRTR transport')
        rpc_imports = set(subprocess.check_output(['xcrun', 'nm', '-uj', rpc_objects[0]], text=True).splitlines())
        if {n for n in rpc_imports if n.startswith('_pagani_adsp_')} != {
                '_pagani_adsp_channel_config', '_pagani_adsp_channel_generation', '_pagani_adsp_send_in_generation'}:
            raise ValueError('sensor file service lacks its session-bound GLINK transport')
        touch_archive = work / 'libPaganiTouch.a'
        touch_objects = [touch_late, geni_touch_late, *(work / f'{name}.o' for name in ('S3910Geni', 'S3910', 'GeniSpi'))]
        subprocess.run(['xcrun', 'ar', 'rcs', touch_archive, *touch_objects], check=True, env=dict(os.environ, ZERO_AR_DATE='1'))
        archive = work / 'libPaganiButtons.a'
        subprocess.run(['xcrun', 'ar', 'rcs', archive, buttons_late], check=True, env=dict(os.environ, ZERO_AR_DATE='1'))
        output = TREE / 'build/pagani-input'
        output.mkdir(exist_ok=True)
        result = dict(hid_revision=HID_REV, graphics_revision=GRAPHICS_REV, kernelcache_sha256=DONOR_SHA256,
                      kernel_target=TRIPLE, authenticated_virtual_slots=len(slots), report_support=report_support,
                      donor_bindings=donor_bindings,
                      buttons_class='PaganiButtons', base_instance_bytes=HID_BASE_BYTES, event_driver=keyboard['IOClass'],
                      buttons_archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                      touch_class='PaganiTouch', touch_provider='PaganiGeniTouchController', mapper_nub='qup1-dma',
                      donor_touchscreen_match={'class': screen['IOClass'], 'manufacturer': screen['Manufacturer']},
                      touch_archive_sha256=hashlib.sha256(touch_archive.read_bytes()).hexdigest(),
                      motion=dict(archive_sha256=hashlib.sha256(motion_archive.read_bytes()).hexdigest(),
                                  members=[obj.name for obj in motion_objects], input_bytes=13, interval_bytes=5,
                                  ssc_indications=3, boundary_reports=30, ssc_session_lifecycle=True,
                                  authenticated_virtual_slots=len(motion),
                                  donor_sensor_personality=sensor_driver['IOPersonalityPublisher'],
                                  donor_sensor_usage_matches=sensor_matches, qrtr_provider_integrated=True,
                                  hub_archive_sha256=hashlib.sha256(hub_archive.read_bytes()).hexdigest(),
                                  hub_members=[obj.name for obj in (hub_obj, *rpc_objects)]),
                      touch_spi_model={'dma': True, 'touchcomm_versions': [1, 2]},
                      dma_lifecycle_cases=['clean', 'recovered', 'busy', 'reset', 'unmap'],
                      touch_contacts=10, touch_report_bytes=62, buttons_report_bytes=2,
                      touch_event_driver=keyboard['IOClass'], touch_contact_subsets=1024,
                      hardware_tested=False)
        if wiring is not None:
            result['button_wiring'], result['touch_wiring'] = wiring
        temp_report = work / 'hid-abi.json'
        temp_report.write_text(json.dumps(result, indent=2) + '\n')
        archive.replace(output / archive.name)
        touch_archive.replace(output / touch_archive.name)
        motion_archive.replace(output / motion_archive.name)
        hub_archive.replace(output / hub_archive.name)
        bindings_archive.replace(output / bindings_archive.name)
        report_archive.replace(output / report_archive.name)
        temp_report.replace(report)
    layouts = len(ELEMENT_SIZES) + len(report_support['device']['classes']) + 1  # includes the DriverKit completion action
    print(f'PASS: native HID archives, {len(report_objects)} report objects, {layouts} donor class layouts, '
          '207 IOHIDDevice slots, 3 SSC motion indications, TouchComm v1/v2 and 1024 contact subsets through IOHIDEventDriver')


if __name__ == '__main__':
    main()
