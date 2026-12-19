"""Unicorn emulation of D60 compiled binder_open (SP/current/preempt/task/pid/file)."""
from pathlib import Path
from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_INVALID
from unicorn.arm_const import *
import hashlib
import json
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
HERE = Path(r'E:\好记星D60\work\port_v6')
APPEND_BASE = 0xc0d62000


def main():
    binary = (HERE / 'binder-payload.bin').read_bytes()
    with (HERE / 'binder-payload.elf').open('rb') as f:
        ef = ELFFile(f)
        syms = {s.name: int(s['st_value']) for s in ef.get_section_by_name('.symtab').iter_symbols()}
    imports = json.loads((HERE / 'binder-payload.json').read_text(encoding='utf-8'))['stock_imports']

    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(0xc0000000, 0x01000000)
    for base in (0xd1000000, 0xd1100000, 0xd1200000, 0xd1300000, 0xd2000000, 0xd3000000):
        mu.mem_map(base, 0x10000)
    mu.mem_write(APPEND_BASE, binary)

    task = 0xd1100000
    fstruct = 0xd1200000
    device = 0xd1300000
    heap = 0xd2000000
    stop = 0xd3000000

    def put32(addr, val):
        mu.mem_write(addr, struct.pack('<I', val))

    def get32(addr):
        return struct.unpack('<I', mu.mem_read(addr, 4))[0]

    # Set up thread_info (at 0xd1000000), task_struct, file, binder_device
    put32(0xd100000c, task)
    put32(task + 0x4, 0xd1000000)
    put32(task + 0x8, 1)
    put32(task + 0x268, 456)
    put32(task + 0x288, task)
    put32(fstruct + 0x84, device + 8)

    calls = []
    faults = []

    def hook(uc, addr, size, name):
        r0 = uc.reg_read(UC_ARM_REG_R0)
        r1 = uc.reg_read(UC_ARM_REG_R1)
        calls.append(name)
        res = 0
        if name == '__kmalloc':
            assert r0 < 4096 and r1 == 0x80d0, (r0, hex(r1))
            res = heap
        elif name == '__init_waitqueue_head':
            put32(r0, 0)
            put32(r0 + 4, r0 + 4)
            put32(r0 + 8, r0 + 4)
        elif name == 'snprintf':
            mu.mem_write(r0, b'456\x00')
            res = 3
        elif name == 'debugfs_create_file':
            res = 0xd1301000
        elif name not in ('mutex_lock', 'mutex_unlock', 'task_nice', '___ratelimit', 'printk'):
            faults.append({'unexpected_stock_call': name})
            uc.emu_stop()
            return
        uc.reg_write(UC_ARM_REG_R0, res)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for name, addr_s in imports.items():
        addr = int(addr_s, 16)
        mu.hook_add(UC_HOOK_CODE, hook, user_data=name, begin=addr, end=addr)

    def invalid(uc, access, addr, size, value, user):
        faults.append({'access': access, 'address': hex(addr), 'pc': hex(uc.reg_read(UC_ARM_REG_PC))})
        return False

    mu.hook_add(UC_HOOK_MEM_INVALID, invalid)
    for reg, val in [
        (UC_ARM_REG_R0, 0),
        (UC_ARM_REG_R1, fstruct),
        (UC_ARM_REG_SP, 0xd1001f00),
        (UC_ARM_REG_LR, stop),
    ]:
        mu.reg_write(reg, val)

    mu.emu_start(syms['binder_open'], stop, count=1_000_000)
    returned = mu.reg_read(UC_ARM_REG_PC) == stop
    res = {
        'payload_sha256': hashlib.sha256(binary).hexdigest(),
        'returned': returned,
        'faults': faults,
        'calls': calls,
        'preempt_count': get32(0xd1000004),
        'task_usage': get32(task + 8),
        'file_private_data': hex(get32(fstruct + 0x84)),
        'proc_task': hex(get32(heap + 0x24)),
        'proc_pid': get32(heap + 0x18),
    }
    res['passed'] = (
        returned and not faults and res['preempt_count'] == 0
        and res['task_usage'] == 2 and get32(fstruct + 0x84) == heap
        and get32(heap + 0x24) == task and get32(heap + 0x18) == 456
    )
    (HERE / 'binder-open-emulation.json').write_text(json.dumps(res, indent=2), encoding='utf-8')
    print(json.dumps(res, indent=2))
    assert res['passed']


if __name__ == '__main__':
    main()
