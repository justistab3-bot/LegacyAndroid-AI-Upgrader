"""Analyze stock D60 Linux 3.10.54 kernel binary using live kallsyms + Capstone."""
from pathlib import Path
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
from capstone.arm import ARM_OP_REG, ARM_OP_MEM, ARM_REG_PC
import hashlib
import json
import lzma
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

D60_ROOT = Path(r'E:\好记星D60')
STOCK_BOOT = D60_ROOT / 'GeekFlashTool_Readback_20261218215447921' / 'BOOTIMG.img'
KALLSYMS = D60_ROOT / 'work' / 'live_baseline' / 'kallsyms.txt'
HERE = D60_ROOT / 'work' / 'port_v6'
HERE.mkdir(parents=True, exist_ok=True)

BASE = 0xc0008000


def align(n, a):
    return (n + a - 1) // a * a


def read_stock_kernel():
    d = STOCK_BOOT.read_bytes()
    ks = struct.unpack_from('<I', d, 8)[0]
    page = struct.unpack_from('<I', d, 36)[0]
    k = d[page:page + ks]
    assert k[:4] == b'\x88\x16\x88\x58' and struct.unpack_from('<I', k, 4)[0] == len(k) - 512
    return k


def load_kallsyms():
    addr_by_name = {}
    name_by_addr = {}
    rows = []
    for line in KALLSYMS.read_text(encoding='utf-8').splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        addr = int(parts[0], 16)
        typ = parts[1]
        name = parts[2]
        if addr == 0:
            continue
        rows.append((addr, typ, name))
        addr_by_name.setdefault(name, addr)
        name_by_addr.setdefault(addr, name)
    rows.sort()
    return addr_by_name, name_by_addr, rows


def next_sym_addr(rows, addr):
    for a, t, n in rows:
        if a > addr and t in ('t', 'T', 'w', 'W'):
            return a
    return addr + 0x400


def disasm_func(cs, img, addr_by_name, rows, name, max_bytes=0x1800):
    start = addr_by_name[name]
    end = min(next_sym_addr(rows, start), start + max_bytes)
    off = start - BASE
    return start, list(cs.disasm(img[off:off + (end - start)], start))


def main():
    kernel = read_stock_kernel()
    (HERE / 'stock-kernel.bin').write_bytes(kernel)
    z = kernel[512:]
    print(f'stock kernel incl MTK hdr: {len(kernel)} bytes, sha256={hashlib.sha256(kernel).hexdigest()}')
    print(f'raw zImage: {len(z)} bytes')

    # Find true XZ start
    xz_start = None
    pos = 0
    while True:
        idx = z.find(b'\xfd7zXZ\x00', pos)
        if idx == -1:
            break
        pos = idx + 1
        try:
            dec = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
            img = dec.decompress(z[idx:])
            if len(img) > 1_000_000:
                xz_start = idx
                oldtail = len(z) - len(dec.unused_data)
                break
        except Exception:
            continue
    assert xz_start is not None, 'XZ stream not found'
    tail = z[oldtail:]
    print(f'XZ start={hex(xz_start)} ({xz_start}), oldtail={hex(oldtail)} ({oldtail}), tail_len={len(tail)}')
    print(f'decompressed Image size={len(img)} ({hex(len(img))}), tail[0]={hex(struct.unpack_from("<I", tail, 0)[0])}')
    assert struct.unpack_from('<I', tail, 0)[0] == len(img)
    assert len(tail) == 60, f'Unexpected tail len {len(tail)}'
    (HERE / 'stock-Image.bin').write_bytes(img)

    # Check tail GOT values
    tail_words = [struct.unpack_from('<I', tail, i)[0] for i in range(0, len(tail), 4)]
    print('tail words:', [hex(w) for w in tail_words])
    print('zImage header word[0x24..0x30]:', [hex(struct.unpack_from('<I', z, o)[0]) for o in range(0x24, 0x34, 4)])

    # Check decoder prefix pointers in [oldtail, len(z)+0x4000]
    prefix = z[:xz_start]
    upper_bound = len(z) + 0x4000
    found_ptrs = {
        hex(i): hex(struct.unpack_from('<I', prefix, i)[0])
        for i in range(0, len(prefix), 4)
        if oldtail <= struct.unpack_from('<I', prefix, i)[0] <= upper_bound
    }
    print('prefix pointers in [oldtail, upper]:', json.dumps(found_ptrs, indent=2))

    # Find PIC GOT-base literals in decoder prefix (exact M8 method)
    cs = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    cs.detail = True
    ins_map = {}
    for addr in range(0x30, xz_start, 4):
        dec_ins = list(cs.disasm(prefix[addr:addr + 4], addr))
        if dec_ins:
            ins_map[addr] = dec_ins[0]
    pic_refs = []
    for addr, i in ins_map.items():
        ops = i.operands
        if i.mnemonic != 'add' or len(ops) != 3 or any(o.type != ARM_OP_REG for o in ops):
            continue
        if ops[1].reg != ARM_REG_PC or ops[0].reg != ops[2].reg:
            continue
        reg = ops[0].reg
        for back in range(4, 36, 4):
            p = ins_map.get(addr - back)
            if p is None:
                break
            po = p.operands
            if (
                p.mnemonic == 'ldr'
                and len(po) == 2
                and po[0].type == ARM_OP_REG
                and po[0].reg == reg
                and po[1].type == ARM_OP_MEM
                and po[1].mem.base == ARM_REG_PC
            ):
                literal = p.address + 8 + po[1].mem.disp
                if 0 <= literal < len(z) - 3:
                    val = struct.unpack_from('<I', z, literal)[0]
                    target = (addr + 8 + val) & 0xffffffff
                    if oldtail <= target <= upper_bound:
                        pic_refs.append({
                            'load': hex(p.address),
                            'add': hex(addr),
                            'literal': hex(literal),
                            'value': hex(val),
                            'target': hex(target),
                        })
                break
            if reg in p.regs_access()[1]:
                break
    print('PIC GOT-base literals:', json.dumps(pic_refs, indent=2))

    # Locate putstr / error / decompress_kernel in prefix
    print('\n=== Prefix entry region 0x8a0..0x9d0 ===')
    for a in range(0x8a0, 0x9e0, 4):
        if a in ins_map:
            print(f'  {hex(a)}: {ins_map[a].mnemonic} {ins_map[a].op_str}')

    # Kallsyms analysis
    addr_by_name, name_by_addr, rows = load_kallsyms()
    print(f'\nLoaded {len(addr_by_name)} unique non-zero symbols')

    # Find binder_init initcall slot
    seq = struct.pack('<3I', addr_by_name['ion_init'], addr_by_name['binder_init'], addr_by_name['ashmem_init'])
    slots = []
    p = 0
    while True:
        idx = img.find(seq, p)
        if idx == -1:
            break
        slots.append(BASE + idx + 4)
        p = idx + 4
    print('binder_init initcall slots:', [hex(x) for x in slots])
    assert len(slots) == 1

    # Disassemble arm_memblock_init
    print('\n=== arm_memblock_init ===')
    _, mem_ins = disasm_func(cs, img, addr_by_name, rows, 'arm_memblock_init', 0x400)
    for i in mem_ins:
        line = f'  {hex(i.address)}: {i.mnemonic:8s} {i.op_str}'
        if i.mnemonic == 'bl' and i.op_str.startswith('#'):
            tgt = int(i.op_str[1:], 16)
            line += f'  ; {name_by_addr.get(tgt, "")}'
        print(line)

    # Disassemble key binder functions
    for fn in ['binder_open', 'binder_update_page_range', 'binder_transaction', 'binder_thread_write', 'binder_ioctl', 'binder_free_proc', 'binder_init']:
        if fn in addr_by_name:
            start, fins = disasm_func(cs, img, addr_by_name, rows, fn, 0x600 if fn in ('binder_transaction', 'binder_thread_write', 'binder_ioctl') else 0x350)
            out_lines = []
            for i in fins:
                extra = ''
                if i.mnemonic in ('bl', 'b') and i.op_str.startswith('#'):
                    try:
                        tgt = int(i.op_str[1:], 16)
                        if tgt in name_by_addr:
                            extra = f'  ; {name_by_addr[tgt]}'
                    except Exception:
                        pass
                out_lines.append(f'{hex(i.address)}: {i.mnemonic:8s} {i.op_str}{extra}')
            (HERE / f'disasm_{fn}.txt').write_text('\n'.join(out_lines), encoding='utf-8')
            print(f'Wrote disasm_{fn}.txt ({len(out_lines)} insns, start={hex(start)})')

    # Save decoder layout JSON
    layout = {
        'base': hex(BASE),
        'stock_kernel_sha256': hashlib.sha256(kernel).hexdigest(),
        'stock_zimage_bytes': len(z),
        'stock_image_bytes': len(img),
        'image_end_va': hex(BASE + len(img)),
        'xz_start': hex(xz_start),
        'old_xz_tail': hex(oldtail),
        'tail_len': len(tail),
        'tail_words': [hex(w) for w in tail_words],
        'prefix_pointers': found_ptrs,
        'pic_refs': pic_refs,
        'binder_initcall_slot': hex(slots[0]),
        'ion_init': hex(addr_by_name['ion_init']),
        'binder_init': hex(addr_by_name['binder_init']),
        'ashmem_init': hex(addr_by_name['ashmem_init']),
        'arm_memblock_init': hex(addr_by_name['arm_memblock_init']),
    }
    (HERE / 'd60-decoder-layout.json').write_text(json.dumps(layout, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
