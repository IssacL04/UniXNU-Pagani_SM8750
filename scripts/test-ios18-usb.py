#!/usr/bin/env python3
"""Verify the PKX110 USB resources and the USB matching chain retained for Darwin 24."""
from pathlib import Path
import json
import runpy
import struct
import subprocess
import sys
import tempfile

from unixnu import cli, devicetree, kernel, payload
from unixnu.config import Context


def check_hardware(nodes, live):
    bus = '/device-tree/arm-io'
    offset, base, span = struct.unpack('<QQQ', nodes[bus]['ranges'])
    assert offset == 0
    usb = nodes[bus + '/usb-device']
    phy = nodes[bus + '/usb2-phy']
    smmu = nodes[bus + '/apps-smmu']
    gic = nodes[bus + '/intc']

    core, = (n for n in live.walk() if n.strings('compatible') == ['snps,dwc3'])
    handles = {n.scalar('phandle'): n for n in live.walk() if 'phandle' in n.properties}
    live_phy = handles[core.cells('usb-phy')[0]]
    smmu_handle, sid, mask = core.cells('iommus')
    assert (sid, mask) == (0x40, 0)
    for node, source, name in ((usb, core, None), (phy, live_phy, 'eusb2_phy_base'),
                               (smmu, handles[smmu_handle], None)):
        relative, size = struct.unpack('<QQ', node['reg'])
        index = 0 if name is None else source.strings('reg-names').index(name)
        assert relative + size <= span and (base + relative, size) == devicetree.registers(source)[index]
    assert usb['compatible'] == core.properties['compatible']
    assert phy['compatible'] == live_phy.properties['compatible']
    assert usb['phys'] == phy['phandle'] and phy['#phy-cells'] == bytes(4)
    assert usb['phy-names'] == b'usb2-phy\0'
    assert usb['iommus'] == smmu['phandle'] + struct.pack('<II', sid, mask)
    assert usb['dma-coherent'] == core.properties['dma-coherent'] == b''
    reservation = handles[core.scalar('memory-region')]
    assert 'reg' not in reservation.properties
    cells = reservation.cells('iommu-addresses')
    assert core.parent.scalar('#address-cells') == core.parent.scalar('#size-cells') == 2 and len(cells) == 10
    reserved = []
    for device, hi, lo, size_hi, size_lo in (cells[:5], cells[5:]):
        assert device == core.scalar('phandle')
        start, length = (hi << 32) | lo, (size_hi << 32) | size_lo
        reserved.append((start, start + length))
    iova, length = struct.unpack('<QQ', usb['qcom,iommu-geometry'])
    assert sorted(reserved) == [(0, iova), (iova + length, 1 << 64)]
    assert usb['interrupt-parent'] == gic['phandle']
    irq = struct.unpack('<III', usb['interrupts'])
    assert list(irq) == core.cells('interrupts') == [0, 133, 4]
    assert usb['maximum-speed'] == core.properties['maximum-speed'] == b'high-speed\0'
    assert core.strings('dr_mode') == ['otg'] and usb['dr_mode'] == b'peripheral\0'
    print(f'PASS: DWC3 registers, M31 PHY, GIC SPI {irq[1]} (INTID {32 + irq[1]}), '
          f'SMMU stream {sid:#x}, IOVA [{iova:#x}, {iova + length:#x}) and USB 2.0 high-speed device role')
    return usb['configuration-string'].removesuffix(b'\0').decode()


def check_prelink(ctx, configuration):
    spec = ctx.board['kernel']['prelink']
    sys.path.insert(0, str((ctx.tree / spec['tool']).parent))
    from fileset_emit import dependency_closure, prelink_info, rebase_collection
    from kc_image import Image

    donor = Image(kernel.donor_kernelcache(ctx, spec).read_bytes())
    roots = set(spec['roots'])
    family = 'com.apple.iokit.IOUSBDeviceFamily'
    mux = 'com.apple.driver.AppleUSBDeviceMux'
    common = 'com.apple.driver.usb.AppleUSBCommon'
    closure = dependency_closure(donor, roots)
    assert {family, mux} <= roots and {family, mux, common} <= closure
    assert {family, mux, common} <= donor.entries.keys()
    assert 'com.apple.driver.AppleUSBXDCI' not in donor.entries
    # Run the same metadata filter used by emit_images. Dependencies lose
    # their matching personalities unless the device selects them as roots.
    identifier, address = spec['early_security_init'].split('=')
    def retained_bundles(selected, dependencies):
        collection, _, _ = rebase_collection(donor, donor.base, dependencies, {identifier: int(address, 0)}, selected)
        entries = prelink_info(collection)[1]['_PrelinkInfoDictionary']
        return {e['CFBundleIdentifier']: e for e in entries}

    bundles = retained_bundles(roots, closure)
    before = roots - {family, mux}
    other = retained_bundles(before, dependency_closure(donor, before))
    assert bundles.keys() - other.keys() == {family, mux, common}
    assert all(bundles[name] == entry for name, entry in other.items())
    config = bundles[family]['IOKitPersonalities']['Configuration-' + configuration]
    assert config['IOProviderClass'] == 'IOUSBDeviceController' and config['IOClass'] == 'IOUSBDeviceConfigurator'
    assert config['IOPropertyMatch'] == {'ConfigurationType': configuration}
    descriptor, = config['DeviceDescription']['ConfigurationDescriptors']
    interface, = descriptor['Interfaces']
    personality, = bundles[mux]['IOKitPersonalities'].values()
    assert personality['IOClass'] == 'AppleUSBDeviceMux' and personality['IOProviderClass'] == 'IOUSBDeviceInterface'
    assert personality['IOPropertyMatch'] == {'USBDeviceFunction': interface} and interface == 'AppleUSBMux'
    assert personality['IOResourceMatch'] == 'IOBSD' and common in bundles
    print(f'PASS: {len(roots)} roots, {len(closure)} retained bundles, '
          f'{configuration} -> {interface} -> AppleUSBDeviceMux with IOBSD')


def board_adt(ctx):
    return devicetree.generate(devicetree.compile_hardware(ctx), ctx.board, unique_chip_id='123456789abcdef')


def check_controller(device, ctx):
    usb_dir = device / 'drivers/PaganiUsb'
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        core_obj = temp / 'dwc3_core.o'
        host_bin = temp / 'dwc3_host'
        flags = ['-O1', '-g', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                 '-Wall', '-Wextra', '-Werror', '-I', str(usb_dir)]
        subprocess.run(['clang', '-std=c11', *flags, '-c', str(usb_dir / 'Dwc3Core.c'), '-o', str(core_obj)], check=True)
        subprocess.run(['clang++', '-std=c++17', *flags, str(usb_dir / 'Test/dwc3_host.cpp'), str(core_obj),
                        '-o', str(host_bin)], check=True)
        subprocess.run([str(host_bin)], check=True)

    personalities = (device / 'profiles/os/ios-18.7.11-22H384/patches/xnu/pagani-iokit-personalities.patch').read_text()
    for token in ("'IOClass'         = PaganiUsbController;", "'IONameMatch'     = 'usb-device';",
                  "'IOMatchCategory' = PaganiUsbController;"):
        assert token in personalities, f'missing personality token {token}'

    archive = ctx.tree / 'build/pagani-usb/libPaganiUsb.a'
    if archive.is_file():
        report = json.loads((ctx.tree / 'build/pagani-usb/build-report.json').read_text())
        assert report['authenticated_virtual_slots'] == 235
        assert report['base_instance_bytes'] == 0x230
        assert report['original_stub_count'] >= 50
        defined = subprocess.check_output(['llvm-nm', '--defined-only', str(archive)], text=True)
        for sym in ('_pagani_usb_start', '_pagani_usb_registered', '__GLOBAL__sub_I_PaganiUsbController.cpp',
                    '__ZN19PaganiUsbController10gMetaClassE', '__ZTV19PaganiUsbController',
                    '_pagani_dwc3_init', '_pagani_dwc3_poll_events'):
            assert sym in defined, f'missing {sym} in {archive}'
        print(f'PASS: libPaganiUsb.a verified ({report["authenticated_virtual_slots"]} PAC slots, '
              f'{report["original_stub_count"]} donor stubs, late OSMetaClass registration)')

    kjson = ctx.tree.parent / 'kernel/kernel.json'
    if kjson.is_file():
        kr = json.loads(kjson.read_text())
        usb_branches = [b for b in kr.get('native_original_branches', [])
                        if b.get('owner') == 'com.apple.iokit.IOUSBDeviceFamily']
        hid_branches = [b for b in kr.get('native_original_branches', [])
                        if b.get('owner') == 'com.apple.iokit.IOHIDFamily']
        if archive.is_file():
            assert len(usb_branches) >= 50, f'expected >=50 IOUSBDeviceFamily original branches, got {len(usb_branches)}'
            print(f'PASS: kernel.macho rebound {len(usb_branches)} IOUSBDeviceFamily + {len(hid_branches)} IOHIDFamily .original branches')


def main():
    device = Path(__file__).resolve().parents[1]
    decode = runpy.run_path(str(device / 'scripts/test-adt.py'))['decode']
    legacy, target = (Context(cli.parser().parse_args(
        ['status', '-D', str(device), '--os', version, *sys.argv[1:]])) for version in ('17', '18'))
    legacy_nodes = decode(board_adt(legacy))
    assert '/device-tree/arm-io/usb-device' not in legacy_nodes
    assert '/device-tree/arm-io/usb2-phy' not in legacy_nodes
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory) / 'stage'
        stage.mkdir()
        (stage / 'kernel.macho.adt').write_bytes(board_adt(target))
        image = Path(directory) / 'payload.img'
        payload.write_volume(stage, image, 'UNIXNU', 64)
        nodes = decode(subprocess.check_output(['mtype', '-i', image, '::/kernel.macho.adt']))
    live = devicetree.read_fdt((device / 'sysinfo/live.dtb').read_bytes())
    check_prelink(target, check_hardware(nodes, live))
    check_controller(device, target)


if __name__ == '__main__':
    main()
