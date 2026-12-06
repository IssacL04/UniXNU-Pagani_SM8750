"""Execute the PKX110 native PAC reset sequence with modeled RNDR inputs."""
import re

from unicorn import UC_HOOK_CODE
from unicorn import arm64_const as arm

PRIVATE = ((1, 2), (1, 3), (2, 2), (2, 3), (3, 0), (3, 1))
ADDRESS = ((1, 0), (1, 1), (2, 0), (2, 1))


def read_keys(cpu, regs):
    return tuple(cpu.cpr_read(3, 0, 2, crm, op2) for crm, op2 in regs)


def execute(cpu, first, last):
    # Unicorn implements its end address as WFI, which can trap at EL0.
    hook = cpu.hook_add(UC_HOOK_CODE, lambda uc, *_: uc.emu_stop(), begin=last, end=last)
    try:
        cpu.emu_start(first, 0, count=1500000)
    finally:
        cpu.hook_del(hook)
    assert cpu.reg_read(arm.UC_ARM64_REG_PC) == last, (hex(first), hex(last))


class NativePacReset:
    def __init__(self, dis):
        rng, = (int(pc, 16) for pc in re.findall(r'^\s*([a-f0-9]+):\s+mrs\s+x1, (?:S3_3_C2_C4_0|RNDR)$', dis, re.M))
        reset_code = dis[:dis.index(f'{rng:x}:')]
        feature = int(re.findall(r'^\s*([0-9a-f]+):\s+mrs\s+x1, ID_AA64ISAR0_EL1$', reset_code, re.M)[-1], 16)
        halt = int(re.findall(r'^\s*([0-9a-f]+):\s+b\s+0x\1$', reset_code, re.M)[-1], 16)
        # The boot bank address is loaded before the warm-reset branch immediately ahead of ISAR0.
        begin = int(re.findall(r'^\s*([0-9a-f]+):\s+adrp\s+x0, .*$', reset_code, re.M)[-1], 16)
        reads = [int(pc, 16) for pc in re.findall(r'^\s*([0-9a-f]+):\s+mrs\s+x1, AP(?:IB|DB|GA|IA|DA)Key(?:Lo|Hi)_EL1$', dis, re.M)]
        assert len(reads) == 10
        last_check = dis[dis.index(f'{reads[-1]:x}:'):]
        boot_end = int(re.search(r'^\s*([0-9a-f]+):\s+b.ne\s+' + hex(halt) + '$', last_check, re.M)[1], 16) + 4
        self.feature, self.rng, self.reads = feature, rng, reads
        self.begin, self.boot_end, self.halt = begin, boot_end, halt

    def run(self, cpu, draws, *, warm=False, has_rng=True, success=True, bad_read=None):
        pending = iter(draws)

        def read(cpu, pc, size, _):
            if pc == self.feature:
                cpu.reg_write(arm.UC_ARM64_REG_X1, int(has_rng) << 60)
            elif pc == self.rng:
                value = next(pending)
                cpu.reg_write(arm.UC_ARM64_REG_X1, 0 if value is None else value)
                cpu.reg_write(arm.UC_ARM64_REG_NZCV, 1 << 30 if value is None else 0)
            else:
                cpu.reg_write(arm.UC_ARM64_REG_X1, read_keys(cpu, PRIVATE + ADDRESS)[bad_read] ^ 1)
            cpu.reg_write(arm.UC_ARM64_REG_PC, pc + size)

        inputs = [self.feature, self.rng]
        if bad_read is not None:
            inputs.append(self.reads[bad_read])
        hooks = [cpu.hook_add(UC_HOOK_CODE, read, begin=p, end=p) for p in inputs]
        cpu.reg_write(arm.UC_ARM64_REG_X21, int(warm))
        try:
            execute(cpu, self.begin, self.boot_end if success else self.halt)
        finally:
            for hook in hooks:
                cpu.hook_del(hook)
        assert next(pending, 'end') == 'end'
