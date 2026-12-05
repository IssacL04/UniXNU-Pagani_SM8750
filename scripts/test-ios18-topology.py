#!/usr/bin/env python3
"""Check the Darwin 24 CPU lookup against the emitted ADT and the assembled reset entry."""
import json
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess
import sys
import tempfile

from unixnu import cli, devicetree, feeds, kernel
from unixnu.config import Context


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


def main():
    device = Path(__file__).resolve().parents[1]
    ctx = Context(cli.parser().parse_args(['status', '-D', str(device), '--os', '18', *sys.argv[1:]]))
    objdir = ctx.tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT'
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
                        '-o', dtb, device / 'dts/oneplus13t.dts'], check=True)
        nodes = decode(devicetree.generate(dtb, ctx.board, unique_chip_id='123456789abcdef', data=True, trust=True))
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
    print('PASS: 8 ADT affinities, 6+2 cluster lookup, Aff2 reset mask and single Clutch processor set')


if __name__ == '__main__':
    main()
