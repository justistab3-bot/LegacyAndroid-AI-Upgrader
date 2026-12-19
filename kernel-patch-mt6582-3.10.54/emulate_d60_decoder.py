"""Execute D60's original ARM decompressor in Unicorn and compare entire extended Image."""
from pathlib import Path
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_INVALID
from unicorn.arm_const import *
import hashlib
import json
import struct
import sys
import time

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

D60_ROOT = Path(r'E:\好记星D60')
HERE = D60_ROOT / 'work' / 'port_v6'
OUT_DIR = D60_ROOT / 'out' / 'port_v6'


def read_kernel(path: Path) -> bytes:
    d = path.read_bytes()
    ks = struct.unpack_from('<I', d, 8)[0]
    page = struct.unpack_from('<I', d, 36)[0]
    return d[page:page + ks]


def main():
    mode = sys.argv[1]
    assert mode in ('probe', 'binder')
    fname = 'boot_d60_probe.img' if mode == 'probe' else 'boot_d60_binder_safe.img'
    img_path = OUT_DIR / fname
    report = json.loads(img_path.with_suffix('.json').read_text(encoding='utf-8'))
    layout = json.loads((HERE / 'd60-decoder-layout.json').read_text(encoding='utf-8'))

    z = bytearray(read_kernel(img_path)[512:])
    delta = report['compressed_tail_shift']
    got_start = int(layout['tail_words'][9], 16)   # 0x388630? Wait: check prefix GOT start!
    # In M8: tail is at 0x3a53e4, GOT relocated loop is [oldtail+16 .. oldtail+56)
    oldtail = int(layout['old_xz_tail'], 16)
    got_lo = oldtail + 16 + delta
    got_hi = oldtail + 56 + delta
    load = 0x82000000
    output = 0x80008000
    heap = 0x84000000
    stop = 0x8500f000

    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(0x80000000, 0x02000000)
    mu.mem_map(load, 0x00800000)
    mu.mem_map(heap, 0x01000000)
    mu.mem_map(0x85000000, 0x10000)

    # Relocate GOT entries just as arch/arm/boot/compressed/head.S does
    for off in range(got_lo, got_hi, 4):
        val = struct.unpack_from('<I', z, off)[0]
        struct.pack_into('<I', z, off, val + load)
    mu.mem_write(load, bytes(z))

    logs, errors = [], []

    def cstr(addr):
        return bytes(mu.mem_read(addr, 256)).split(b'\x00')[0].decode('utf-8', errors='replace')

    def uart(uc, addr, size, user):
        logs.append(cstr(uc.reg_read(UC_ARM_REG_R0)))
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def fatal(uc, addr, size, user):
        errors.append(cstr(uc.reg_read(UC_ARM_REG_R0)))
        uc.emu_stop()

    def invalid(uc, access, addr, size, value, user):
        errors.append({'access': access, 'address': hex(addr), 'pc': hex(uc.reg_read(UC_ARM_REG_PC))})
        return False

    mu.hook_add(UC_HOOK_CODE, uart, begin=load + 0x8c0, end=load + 0x8c0)
    mu.hook_add(UC_HOOK_CODE, fatal, begin=load + 0x930, end=load + 0x930)
    mu.hook_add(UC_HOOK_MEM_INVALID, invalid)

    for reg, val in [
        (UC_ARM_REG_R0, output),
        (UC_ARM_REG_R1, heap),
        (UC_ARM_REG_R2, heap + 0x00ffffff),
        (UC_ARM_REG_R3, 0x6582),
        (UC_ARM_REG_SP, 0x8500e000),
        (UC_ARM_REG_LR, stop),
    ]:
        mu.reg_write(reg, val)

    expected = (HERE / f'{mode}-extended-Image.bin').read_bytes()
    t0 = time.time()
    pc = load + 0x98c
    for batch in range(16):
        mu.emu_start(pc, stop, timeout=30_000_000, count=1_200_000_000)
        pc = mu.reg_read(UC_ARM_REG_PC)
        if pc == stop or errors:
            break
        cur = bytes(mu.mem_read(output, len(expected)))
        pref = next((i for i, (a, b) in enumerate(zip(cur, expected)) if a != b), len(expected))
        print(json.dumps({'batch': batch + 1, 'pc': hex(pc), 'matching_prefix_bytes': pref, 'seconds': round(time.time() - t0, 1)}), flush=True)

    actual = bytes(mu.mem_read(output, len(expected)))
    res = {
        'image_sha256': hashlib.sha256(img_path.read_bytes()).hexdigest(),
        'decoder_executed_in_unicorn': True,
        'uart_intercepted': True,
        'returned': pc == stop,
        'pc': hex(pc),
        'output_matches_entire_extended_image': actual == expected,
        'bytes_compared': len(expected),
        'messages': logs,
        'errors': errors,
        'seconds': round(time.time() - t0, 2),
        'hardware_tested': False,
    }
    (HERE / f'{mode}-decoder-emulation.json').write_text(json.dumps(res, indent=2), encoding='utf-8')
    print(json.dumps(res, indent=2))
    assert pc == stop and actual == expected and not errors


if __name__ == '__main__':
    main()
