#!/usr/bin/env python3
"""Check Darwin 24 CPU discovery, reset and timer calibration against the emitted ADT."""
import json
import os
from pathlib import Path
import plistlib
import re
import runpy
import struct
import subprocess
import sys
import tempfile

from unixnu import cli, devicetree, feeds, kernel, payload
from unixnu.config import Context
from unixnu.profiles import resolve_path


def preprocess(objdir, name, flags, env):
    record = json.loads((objdir / (name + '.o.json')).read_text().strip().rstrip(','))
    arguments = iter(record['arguments'])
    command = []
    for arg in arguments:
        if arg in ('-o', '-MF', '-MT', '-MQ', '-MJ'):
            next(arguments)
        elif arg not in ('-c', '-MD', '-MMD', '-MP'):
            command.append(arg)
    return subprocess.check_output(command + flags, cwd=record['directory'], env=env, text=True,
                                   stderr=subprocess.DEVNULL)


def catalogue_entries(table):
    # The built-in catalogue uses OSUnserialize's ASCII dictionaries and sized integers.
    tokens = iter(re.findall(r"'[^']*'|[^\s(){}=;,]+|[(){}=;,]", table))

    def dictionary():
        result = {}
        for key in tokens:
            if key == '}':
                return result
            key = key.strip("'")
            assert key not in result and next(tokens) == '='
            value = next(tokens)
            if value == '{':
                value = dictionary()
            elif value in ('.true.', '.false.'):
                value = value == '.true.'
            elif re.fullmatch(r'\d+:\d+', value):
                value = int(value.split(':')[0])
            else:
                value = value.strip("'")
            result[key] = value
            assert next(tokens) == ';'
        raise ValueError('unterminated catalogue dictionary')

    entries = []
    assert next(tokens) == '('
    while True:
        assert next(tokens) == '{'
        entries.append(dictionary())
        separator = next(tokens)
        if separator == ')':
            break
        assert separator == ','
    assert next(tokens, None) is None
    return entries


def check_personalities(temp, objdir, nodes, ufs, battery, buttons, touch, motion, adsp, family_plist, kconfig='DEVELOPMENT'):
    obj = objdir.parents[1] / f'iokit/{kconfig}/KernelConfigTables.cpo'
    section = temp / 'personalities'
    subprocess.run(['llvm-objcopy', '--dump-section', f'__TEXT,__cstring={section}', obj, temp / 'table.o'],
                   check=True)
    table, = (s.decode() for s in section.read_bytes().split(b'\0') if b'IOPanicPlatform' in s)
    entries = catalogue_entries(table)
    def entry(name):
        found, = (e for e in entries if e['IOClass'] == name)
        return found

    root = nodes['/device-tree']['compatible'].rstrip(b'\0').split(b'\0')
    platform = entry('ArmDTPlatform')
    assert platform['IOProviderClass'] == 'IOPlatformExpertDevice' and platform['IONameMatch'].encode() in root
    for name, enabled in [('PaganiBattery', battery), ('PaganiButtons', buttons), ('PaganiMotionHub', motion and adsp)]:
        assert any(e['IOClass'] == name for e in entries) == enabled
        if enabled:
            service = entry(name)
            assert service['IOProviderClass'] == platform['IOClass'] and service['IOMatchCategory'] == name
    sensor_domain = nodes['/device-tree/arm-io/adsp-sensor-dma']
    sensor_smmu, = struct.unpack('<I', nodes['/device-tree/arm-io/apps-smmu']['phandle'])
    assert struct.unpack('<6I', sensor_domain['iommus']) == (sensor_smmu, 0x1004, 0x80, sensor_smmu, 0x1044, 0x20)
    assert sensor_domain['dma-coherent'] == b'' and sensor_domain['qcom,fastrpc-context-bank'] == struct.pack('<I', 4)
    assert any(e['IOClass'] == 'PaganiSensorFiles' for e in entries) == (motion and adsp)
    if motion and adsp:
        files = entry('PaganiSensorFiles')
        assert files['IOProviderClass'] == 'IOMapper' and files['IOMatchCategory'] == 'PaganiSensorFiles'
        assert files['IOParentMatch'] == {'IOProviderClass': 'IOPlatformDevice', 'IONameMatch': 'adsp-sensor-dma'}
    assert any(e['IOClass'] == 'PaganiTouch' for e in entries) == touch
    assert any(e['IOClass'] == 'PaganiGeniTouchController' for e in entries) == touch
    smmu = nodes['/device-tree/arm-io/apps-smmu']
    domain = nodes['/device-tree/arm-io/qup1-dma']
    assert struct.unpack('<QQ', domain['qcom,iommu-geometry']) == (0x40000000, 0x10000000)
    assert domain['dma-coherent'] == smmu['dma-coherent'] == b''
    handle, sid, mask = struct.unpack('<III', domain['iommus'])
    assert handle and handle == struct.unpack('<I', smmu['phandle'])[0] and (sid, mask) == (0xa3, 0)
    offset, length = struct.unpack('<QQ', smmu['reg'])
    start, physical, span = struct.unpack('<QQQ', nodes['/device-tree/arm-io']['ranges'])
    assert start <= offset and offset + length <= start + span and (physical + offset - start, length) == (0x15000000, 0x100000)
    assert sum(e['IOClass'] == 'IOHIDEventDriver' for e in entries) == int(touch) + int(motion)
    if touch:
        controller = entry('PaganiGeniTouchController')
        assert controller['IOProviderClass'] == 'IOMapper' and controller['IOMatchCategory'] == controller['IOClass']
        assert controller['IOParentMatch'] == {'IOProviderClass': 'IOPlatformDevice', 'IONameMatch': 'qup1-dma'}
        service = entry('PaganiTouch')
        assert service['IOProviderClass'] == 'PaganiTouchController' and service['IOMatchCategory'] == 'PaganiTouch'
        event_driver, = (e for e in entries if e['IOClass'] == 'IOHIDEventDriver' and e.get('Transport') == 'SPI')
        assert event_driver['DigitizerCollectionDispatch'] is True  # IOHIDEventDriver requires kOSBooleanTrue.
        assert event_driver == {
            'CFBundleIdentifier': 'com.apple.iokit.IOHIDFamily', 'IOClass': 'IOHIDEventDriver',
            'IOProviderClass': 'IOHIDInterface', 'IOParentMatch': {'IOProviderClass': 'PaganiTouch'},
            'IOPropertyMatch': {'Product': 'Pagani S3910'}, 'Transport': 'SPI',
            'PrimaryUsagePage': 13, 'PrimaryUsage': 4, 'DigitizerCollectionDispatch': True,
        }
    motion_drivers = [e for e in entries if e['IOClass'] == 'IOHIDEventDriver' and e.get('Transport') == 'QRTR']
    assert motion_drivers == ([{
        'CFBundleIdentifier': 'com.apple.iokit.IOHIDFamily', 'IOClass': 'IOHIDEventDriver',
        'IOProviderClass': 'IOHIDInterface', 'IOParentMatch': {'IOProviderClass': 'PaganiMotionDevice'},
        'Transport': 'QRTR', 'PrimaryUsagePage': 32, 'HIDDefaultBehavior': '',
    }] if motion else [])
    cpu = entry('ArmCpu')
    assert cpu['IOProviderClass'] == 'IOPlatformDevice'
    targets = [key for key, props in nodes.items() if props.get('device_type') == cpu['IONameMatch'].encode() + b'\0']
    assert sorted(targets) == [f'/device-tree/cpus/cpu{i}' for i in range(8)]
    assert any(e['IOClass'] == 'NativeUfs' for e in entries) == ufs
    if ufs:
        storage = entry('NativeUfs')
        assert storage['IOProviderClass'] == 'IOPlatformExpertDevice' and storage['IONameMatch'].encode() in root
        assert storage['IOMatchCategory'] == 'NativeUfsRoot'
    published = plistlib.loads(family_plist.read_bytes())['IOKitPersonalities'] if family_plist else {}
    for name in ('IOBlockStorageDriver', 'IOMediaBSDClient'):
        assert any(e['IOClass'] == name for e in entries) == bool(family_plist)
        if family_plist:
            assert entry(name) == published[name], name
    print(f'PASS: compiled IOKit table matches the board and eight CPU nodes, '
          f'battery {"enabled" if battery else "off"}, buttons {"enabled" if buttons else "off"}, '
          f'touch {"enabled" if touch else "off"}, motion {"enabled" if motion else "off"}, '
          f'UFS root {"enabled" if ufs else "off"}, native storage personalities {2 if family_plist else 0}')


def disassemble(obj, symbol):
    return subprocess.check_output(['llvm-objdump', '-dr', '--disassemble-symbols=' + symbol, obj], text=True)


def check_calendar(tree, nodes, args, capture, kconfig='DEVELOPMENT'):
    assert [arg for arg in args if arg.split('=')[0] == 'pagani-rtc'] == ['pagani-rtc=1']
    assert nodes['/device-tree/chosen']['pagani-build-time'] == struct.pack('<I', 1784692211)
    # XNU waits for IORTC before it initializes the calendar through the platform expert.
    kernel = tree / f'build/xnu/ios-obj/{kconfig}_ARM64_BCM2837/iokit/{kconfig}/IOStartIOKit.cpo'
    platform = tree / 'build/armdt-platform/ArmDTPlatform.o'
    assert b'IORTC\0' in kernel.read_bytes() and b'IORTC\0' in platform.read_bytes()

    init = disassemble(kernel, '_IOKitInitializeTime')
    assert init.index('waitForService') < init.index('_clock_initialize_calendar')
    start = disassemble(platform, '__ZN13ArmDTPlatform5startEP9IOService')
    read_clock = re.search(r'ARM64_RELOC_BRANCH26\s+(__ZL\d+rtcSeconds\w*)', start)[1]
    sample = disassemble(platform, read_clock)
    assert sample.index('rtcRead') < sample.index('publishResource')
    print('PASS: Darwin 24 IORTC wait, board calendar, driver publication and donor build-time floor')
    if capture.is_file():
        hardware = devicetree.read_fdt(capture.read_bytes())
        rtc, = [node for node in hardware.walk() if node.enabled() and 'qcom,pmk8350-rtc' in node.strings('compatible')]
        arbiter = rtc.parent.parent
        regions = dict(zip(arbiter.strings('reg-names'), devicetree.registers(arbiter), strict=True))
        header = (tree / 'drivers/PaganiArmDTPlatform/PlatformRtc.h').read_text()
        constants = {key: int(value, 16) for key, value in re.findall(r'^#define PRTC_(\w+) (0x[0-9a-fA-F]+)', header, re.M)}
        reg = dict(zip(rtc.strings('reg-names'), rtc.cells('reg'), strict=True))
        assert arbiter.scalar('qcom,ee') == 0 and constants['PPID'] == (rtc.parent.cells('reg')[0] << 8 | reg['rtc'] >> 8)
        for name, prefix in [('core', 'CORE'), ('cnfg', 'CNFG'), ('obsrvr', 'OBS')]:
            address, length = regions[name]
            assert constants[prefix + '_BASE'] == address and 0 < constants[prefix + '_BYTES'] <= length
        print('PASS: captured PMIC peripheral, SPMI observer and register windows match the platform driver')


def check_timer(temp, objdir, env, nodes):
    pexpert = objdir.parents[1] / 'pexpert' / objdir.name
    asm = subprocess.check_output(['llvm-objdump', '-d', '--disassemble-symbols=_pe_identify_machine',
                                   pexpert / 'pe_identify_machine.o'], text=True)
    assert re.search(r'\bmrs\s+x\d+, CNTFRQ_EL0\b', asm)
    frequencies = [struct.unpack('<I', nodes[f'/device-tree/cpus/cpu{i}']['timebase-frequency'])[0]
                   for i in range(8)]
    assert frequencies == [19200000] * 8
    # Exercise the actual platform callback and XNU's ticks-to-nanoseconds calculation.
    setup = preprocess(pexpert, 'pe_init', ['-E', '-P'], env)
    clock = preprocess(objdir, 'rtclock', ['-E', '-P'], env)
    dispatch = re.search(r'PE_call_timebase_callback\(void\)\s*\{.*?\n\}', setup, re.S).group()
    calibrate = re.search(r'timebase_callback\(struct timebase_freq_t \* freq\)\s*\{.*?\n\}', clock, re.S).group()
    source = temp / 'timer.c'
    source.write_text('''#include <stdint.h>
#include <assert.h>
#include <stdlib.h>
static void panic(const char *format, ...) { (void)format; abort(); }
static struct { unsigned long timebase_frequency_hz; } gPEClockFrequencyInfo;
struct timebase_freq_t { unsigned long timebase_num, timebase_den; };
static void (*gTimebaseCallback)(struct timebase_freq_t *);
static struct {
    struct { uint32_t numer, denom; } rtc_timebase_const;
    uint32_t rtc_sec_divisor, rtc_usec_divisor;
} RTClockData;
static void
''' + calibrate + '\nstatic void\n' + dispatch + '''
int main(void) {
    gPEClockFrequencyInfo.timebase_frequency_hz = BOARD_COUNTER_HZ;
    gTimebaseCallback = timebase_callback;
    PE_call_timebase_callback();
    assert(RTClockData.rtc_sec_divisor == BOARD_COUNTER_HZ);
    assert(RTClockData.rtc_timebase_const.numer == 625 && RTClockData.rtc_timebase_const.denom == 12);
}
''')
    subprocess.run(['cc', '-Wall', '-Werror', f'-DBOARD_COUNTER_HZ={frequencies[0]}', source, '-o', temp / 'timer'], check=True)
    subprocess.run([temp / 'timer'], check=True)


def check_registration(temp, tree, machine):
    # The selected !USE_APPLEARMSMP path boots a CPU in ml_processor_register.
    registration = re.search(r'\bml_processor_register\(ml_processor_info_t \*in_processor_info,.*?\n\}', machine, re.S).group()
    assert 'processor_boot(processor);' in registration
    src = (tree / 'drivers/PaganiArmCpu/ArmCpu.cpp').read_text()
    helper = re.search(r'static void noteCpuRegistration .*?\n\}', src, re.S).group()
    obj = tree / 'build/armcpu/ArmCpu.o'
    for method in ('__ZN6ArmCpu5startEP9IOService', '__ZN6ArmCpu15finishSecondaryEv'):
        code = disassemble(obj, method)
        registered = code.index('ARM64_RELOC_BRANCH26\t_ml_processor_register')
        after = code[registered:]
        outlined = re.search(r'ARM64_RELOC_BRANCH26\s+(\S+noteCpuRegistration\S*)', after)
        if outlined:
            after = disassemble(obj, outlined[1])
        done = after.index('ARM64_RELOC_BRANCH26\t_ml_cpu_init_completed')
        assert '_gIOAllCPUInitializedKey' in after[done:]
    program = temp / 'registration.cpp'
    fixture = Path(__file__).with_name('fixtures') / 'pagani-cpu-registration.cpp'
    program.write_text(fixture.read_text().replace('/* REGISTRATION */', helper))
    subprocess.run(['c++', '-std=c++17', '-pthread', '-Wall', '-Wextra', '-Werror', program,
                    '-o', temp / 'registration'], check=True)
    for count in range(1, 9):
        for scenario in ('last', 'all'):
            subprocess.run([temp / 'registration', str(count), scenario], check=True)
    print('PASS: 1..8 registrations, incomplete sets, concurrent completions and duplicates')


def main():
    device = Path(__file__).resolve().parents[1]
    ctx = Context(cli.parser().parse_args(['status', '-D', str(device), '--os', '18', *sys.argv[1:]]))
    flags = {**os.environ, **kernel.xnu_env(ctx)}
    kconfig = flags.get('XNU_KERNEL_CONFIG', 'DEVELOPMENT')
    objdir = ctx.tree / f'build/xnu/ios-obj/{kconfig}_ARM64_BCM2837/osfmk/{kconfig}'
    env = {**os.environ, **kernel.version_env(feeds.resolve(ctx), ctx)}
    if sys.platform.startswith('linux'):
        env.update(kernel.linux_env(ctx))
    defines = preprocess(objdir, 'machine_routines', ['-E', '-dM'], env)
    for setting in ('MAX_CPUS 8', 'MAX_CPU_CLUSTERS 2', 'HAS_CLUSTER 1', 'NO_CPU_OVRD 1'):
        assert '#define ' + setting in defines.splitlines(), setting
    macros = [line for line in defines.splitlines()
              if re.match(r'#define (MPIDR_(CPU|CLUSTER)_ID\(|MPIDR_AFF[012]_(MASK|SHIFT|WIDTH) )', line)]
    compiled = preprocess(objdir, 'machine_routines', ['-E', '-P'], env)
    lookup = re.search(r'\bml_get_cpu_number\(uint32_t phys_id\)\s*\{.*?\n\}', compiled, re.S).group()
    sched = preprocess(objdir, 'sched_clutch', ['-E', '-P'], env)
    clutch = sched.split('const struct sched_dispatch_table sched_clutch_dispatch = {', 1)[1].split('};', 1)[0]
    assert re.search(r'\.multiple_psets_enabled\s*=\s*(?:0|false|\(\(boolean_t\)\s*0\))', clutch)
    reset = subprocess.check_output(['llvm-objdump', '-d', objdir / 'start.o'], text=True)
    assert re.search(r'and\s+x0, x15, #0xffffff\b', reset)

    decode = runpy.run_path(str(device / 'scripts/test-adt.py'))['decode']
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        dtb = temp / 'board.dtb'
        subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-i', ctx.soc.path / 'dts',
                        '-o', dtb, resolve_path(ctx, ctx.board['device_tree']['source'])], check=True)
        nodes = decode(devicetree.generate(dtb, ctx.board, unique_chip_id='123456789abcdef', data=True, trust=True))
        psci = nodes['/device-tree/psci']
        assert psci['compatible'] == b'arm,psci-1.0\0' and psci['method'] == b'smc\0'
        args = payload.check_args(ctx.board['payload']['kernel_args']).split()
        assert [arg for arg in args if arg.split('=')[0] == 'pagani-halt'] == ['pagani-halt=1']
        ufs = flags.get('XNU_NATIVE_UFS') == '1'
        family_plist = ctx.tree / 'refer/IOStorageFamily/Info.plist' if ufs and flags.get('XNU_NATIVE_UFS_FAMILY_ARCHIVE') else None
        check_personalities(temp, objdir, nodes, ufs, flags.get('XNU_PAGANI_BATTERY') == '1',
                            flags.get('XNU_PAGANI_BUTTONS') == '1', flags.get('XNU_PAGANI_TOUCH') == '1',
                            flags.get('XNU_PAGANI_MOTION') == '1', flags.get('XNU_PAGANI_ADSP') == '1', family_plist, kconfig)
        check_calendar(ctx.tree, nodes, args, device / 'sysinfo/live.dtb', kconfig)
        check_timer(temp, objdir, env, nodes)
        check_registration(temp, ctx.tree, compiled)
        ids = [struct.unpack('<I', nodes[f'/device-tree/cpus/cpu{i}']['reg'])[0] for i in range(8)]
        assert ids == [0, 0x100, 0x200, 0x300, 0x400, 0x500, 0x10000, 0x10100]
        entries = ', '.join('{%d}' % phys for phys in ids)
        main_c = '''
int main(void) {
    for (unsigned i = 0; i < 8; ++i) {
        unsigned mpidr = topology_info.cpus[i].phys_id | 0x81000000;
        assert(ml_get_cpu_number(mpidr) == (int)i);
        assert(MPIDR_CPU_ID(mpidr) == (i < 6 ? i : i - 6));
        assert(MPIDR_CLUSTER_ID(mpidr) == (i >= 6));
    }
    assert(ml_get_cpu_number(0x600) == -1);
    assert(ml_get_cpu_number(0x10200) == -1);
}
'''
        source = temp / 'lookup.c'
        source.write_text('\n'.join(['#include <stdint.h>', '#include <assert.h>', *macros,
                          'static struct { unsigned num_cpus; struct { uint32_t phys_id; } cpus[8]; }',
                          'topology_info = {8, {' + entries + '}};', 'int', lookup, main_c]))
        subprocess.run(['cc', '-Wall', '-Werror', source, '-o', temp / 'lookup'], check=True)
        subprocess.run([temp / 'lookup'], check=True)
    print('PASS: 8 ADT affinities, 6+2 cluster lookup, Aff2 reset mask, single Clutch pset, 19.2 MHz / 625:12 timebase, PSCI 1.0 SMC shutdown')


if __name__ == '__main__':
    main()
