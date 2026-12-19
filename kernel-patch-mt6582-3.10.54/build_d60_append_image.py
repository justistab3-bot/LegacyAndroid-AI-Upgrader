"""Repackage D60 stock zImage with appended payload and build slim auto-fallback BOOTIMG (<= 6 MiB)."""
from pathlib import Path
import gzip
import hashlib
import json
import lzma
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

D60_ROOT = Path(r'E:\好记星D60')
HERE = D60_ROOT / 'work' / 'port_v6'
OUT_DIR = D60_ROOT / 'out' / 'port_v6'
OUT_DIR.mkdir(parents=True, exist_ok=True)
STOCK_BOOT = D60_ROOT / 'GeekFlashTool_Readback_20261218215447921' / 'BOOTIMG.img'
ROOT_ADB_BOOT = D60_ROOT / 'out' / 'boot_root_adb' / 'BOOTIMG.img'

BOOTIMG_LIMIT = 6 * 1024 * 1024
BASE = 0xc0008000
MTK_MAGIC = b'\x88\x16\x88\x58'
CMDLINE = 'security=selinux androidboot.selinux=permissive selinux=1 enforcing=0'


def align(n, a=4):
    return (n + a - 1) // a * a


def read_boot(path: Path):
    d = path.read_bytes()
    assert d[:8] == b'ANDROID!'
    ks = struct.unpack_from('<I', d, 8)[0]
    rs = struct.unpack_from('<I', d, 16)[0]
    ss = struct.unpack_from('<I', d, 24)[0]
    page = struct.unpack_from('<I', d, 36)[0]
    assert ss == 0
    roff = page + align(ks, page)
    rd = d[roff:roff + rs]
    wrap = rd[:512] if rd.startswith(MTK_MAGIC) else None
    payload = rd[512:] if wrap else rd
    return d[:page], d[page:page + ks], wrap, payload


def unpack_cpio(data: bytes) -> dict:
    entries = {}
    pos = 0
    while pos < len(data):
        assert data[pos:pos + 6] in (b'070701', b'070702')
        fields = [int(data[pos + 6 + i * 8:pos + 14 + i * 8], 16) for i in range(13)]
        ns, sz = fields[11], fields[6]
        name = data[pos + 110:pos + 110 + ns - 1].decode('utf-8')
        pos = align(pos + 110 + ns)
        body = data[pos:pos + sz]
        pos = align(pos + sz)
        if name == 'TRAILER!!!':
            break
        entries[name.removeprefix('./').lstrip('/')] = (fields, body)
    return entries


def put(entries, name, data=b'', mode=0o100644):
    if isinstance(data, str):
        data = data.encode('utf-8')
    parent = str(Path(name).parent).replace('\\', '/')
    if parent != '.' and parent not in entries:
        put(entries, parent, b'', 0o40755)
    entries[name] = ([0, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, 0, 0], data)


def pack_cpio(entries: dict) -> bytes:
    out = bytearray()
    for ino, (name, (fields, data)) in enumerate(entries.items(), 100000):
        nf = list(fields)
        nf[0] = ino
        nf[6] = len(data)
        nf[11] = len(name.encode('utf-8')) + 1
        nf[12] = 0
        out += b'070701' + b''.join(f'{n:08x}'.encode('ascii') for n in nf) + name.encode('utf-8') + b'\x00'
        out += b'\x00' * (align(len(out)) - len(out))
        out += data
        out += b'\x00' * (align(len(out)) - len(out))
    trailer = b'TRAILER!!!\x00'
    tf = [0] * 13
    tf[4] = 1
    tf[11] = len(trailer)
    out += b'070701' + b''.join(f'{n:08x}'.encode('ascii') for n in tf) + trailer
    out += b'\x00' * (align(len(out), 512) - len(out))
    return bytes(out)


def mov16(imm: int, top: bool = False) -> int:
    # ARMv7 movw/movt r1, #imm16
    return (0xe3401000 if top else 0xe3001000) | ((imm & 0xf000) << 4) | (imm & 0xfff)


def build_slim_ramdisk(mode: str, rd_wrapper: bytes) -> tuple:
    _, _, _, adb_rd_gz = read_boot(ROOT_ADB_BOOT)
    src = unpack_cpio(gzip.decompress(adb_rd_gz))
    entries = {}
    for d in ('dev', 'proc', 'sys', 'data', 'cache', 'mnt', 'mnt/system', 'sbin', 'system', 'system/bin'):
        put(entries, d, b'', 0o40755)
    # Keep stock D60 init + SELinux policy files + proven static root adbd/busybox
    for k in ('init', 'ueventd.rc', 'sepolicy', 'file_contexts', 'property_contexts', 'seapp_contexts', 'service_contexts'):
        entries[k] = (list(src[k][0]), src[k][1])
    put(entries, 'sbin/adbd', src['sbin/adbd'][1], 0o100755)
    put(entries, 'sbin/busybox', src['sbin/busybox'][1], 0o100755)
    put(entries, 'sbin/ueventd', b'../init', 0o120777)
    put(entries, 'sbin/sh', b'/sbin/busybox', 0o120777)
    for app in (
        'sh', 'id', 'date', 'ls', 'cat', 'dmesg', 'mount', 'umount', 'uname', 'hexdump',
        'ps', 'grep', 'sed', 'head', 'tail', 'find', 'stat', 'df', 'sync', 'sleep',
        'reboot', 'poweroff', 'sha256sum', 'tar', 'dd', 'cp', 'mkdir', 'chmod', 'rm',
    ):
        put(entries, f'system/bin/{app}', b'/sbin/busybox', 0o120777)

    model = 'D60-AppendProbe-v6.0-Tmp' if mode == 'probe' else 'D60-Binder-v6.2-Tmp'
    default_prop = (
        'ro.secure=0\n'
        'ro.debuggable=1\n'
        'ro.adb.secure=0\n'
        'ro.hardware=mt6582\n'
        f'ro.product.model={model}\n'
        'ro.product.brand=D60\n'
        'ro.product.device=j62\n'
        'ro.product.manufacturer=D60\n'
        'ro.zygote=zygote32\n'
        'persist.sys.usb.config=adb\n'
        'persist.service.adb.enable=1\n'
        'service.adb.root=1\n'
    )
    put(entries, 'default.prop', default_prop, 0o100644)

    init_rc = (
        'on early-init\n'
        '    start ueventd\n\n'
        'on charger\n'
        '    trigger late-init\n\n'
        'on init\n'
        '    export PATH /sbin:/system/bin\n'
        '    export ANDROID_ROOT /system\n'
        '    export ANDROID_DATA /data\n'
        '    mkdir /mnt 0755 root root\n'
        '    mkdir /mnt/system 0755 root root\n'
        '    mkdir /cache 0770 system cache\n'
        '    mkdir /dev/pts 0755 root root\n'
        '    mount devpts devpts /dev/pts\n'
        '    mkdir /dev/socket 0755 root root\n'
        '    mkdir /dev/usb-ffs 0770 shell shell\n'
        '    mkdir /dev/usb-ffs/adb 0770 shell shell\n'
        '    mount functionfs adb /dev/usb-ffs/adb uid=2000,gid=2000\n'
        '    write /sys/class/android_usb/android0/f_ffs/aliases adb\n'
        '    chmod 0666 /dev/graphics/fb0\n'
        '    chmod 0666 /dev/mtkfb_vsync\n'
        '    setprop service.adb.root 1\n\n'
        'on late-init\n'
        '    trigger fs\n'
        '    trigger post-fs\n'
        '    trigger boot\n\n'
        'on fs\n'
        '    mount ext4 /dev/block/mmcblk0p6 /cache noatime nosuid nodev\n'
        '    mount ext4 /dev/block/mmcblk0p5 /mnt/system ro\n\n'
        'on post-fs\n'
        '    write /sys/fs/selinux/enforce 0\n'
        '    chmod 0755 /cache\n'
        '    start d60restore\n\n'
        'on boot\n'
        '    write /sys/class/android_usb/android0/enable 0\n'
        '    write /sys/class/android_usb/android0/idVendor 0E8D\n'
        '    write /sys/class/android_usb/android0/idProduct 201C\n'
        '    write /sys/class/android_usb/android0/iManufacturer MediaTek\n'
        f'    write /sys/class/android_usb/android0/iProduct {model}\n'
        '    write /sys/class/android_usb/android0/iSerial ${ro.serialno}\n'
        '    write /sys/class/android_usb/android0/functions adb\n'
        '    write /sys/class/android_usb/android0/enable 1\n'
        '    setprop sys.usb.config adb\n'
        '    setprop sys.usb.state adb\n'
        '    start adbd\n\n'
        'on property:service.adb.root=1\n'
        '    restart adbd\n\n'
        'service ueventd /sbin/ueventd\n'
        '    class core\n'
        '    critical\n\n'
        'service adbd /sbin/adbd\n'
        '    class core\n'
        '    socket adbd stream 0660 system system\n'
        '    disabled\n\n'
        'service d60restore /sbin/busybox sh /sbin/restore-baseline.sh\n'
        '    class core\n'
        '    oneshot\n'
        '    disabled\n'
    )
    put(entries, 'init.rc', init_rc, 0o100644)
    put(entries, 'sbin/restore-baseline.sh', (HERE / 'restore-baseline.sh').read_bytes().replace(b'\r\n', b'\n'), 0o100755)

    cpio = pack_cpio(entries)
    gz = gzip.compress(cpio, compresslevel=9, mtime=0)
    wrap = bytearray(rd_wrapper)
    struct.pack_into('<I', wrap, 4, len(gz))
    return bytes(wrap) + gz, len(gz), len(entries), entries


def main():
    mode = sys.argv[1]
    assert mode in ('probe', 'binder')
    layout = json.loads((HERE / 'd60-decoder-layout.json').read_text(encoding='utf-8'))
    payload_meta = json.loads((HERE / f'{mode}-payload.json').read_text(encoding='utf-8'))
    blob = (HERE / f'{mode}-payload.bin').read_bytes()

    hdr, original, rd_wrap, _ = read_boot(STOCK_BOOT)
    assert hashlib.sha256(original).hexdigest() == layout['stock_kernel_sha256']

    image = bytearray((HERE / 'stock-Image.bin').read_bytes())
    orig_img_len = len(image)
    append_base = payload_meta['base']
    assert append_base == 0xc0d62000
    assert payload_meta['end'] == append_base + len(blob)
    reserve_end = align(payload_meta['end'], 4096)

    # 1. Patch stock Image: ONLY memblock_reserve end (movw/movt r1) & binder_init initcall word
    initcall = int(layout['binder_initcall_slot'], 16)
    assert struct.unpack_from('<I', image, initcall - BASE - 4)[0] == int(layout['ion_init'], 16)
    assert struct.unpack_from('<I', image, initcall - BASE)[0] == int(layout['binder_init'], 16)
    assert struct.unpack_from('<I', image, initcall - BASE + 4)[0] == int(layout['ashmem_init'], 16)

    patches = []

    def patch(addr, old, new, reason):
        off = addr - BASE
        actual = struct.unpack_from('<I', image, off)[0]
        assert actual == old, (hex(addr), hex(actual), hex(old))
        struct.pack_into('<I', image, off, new)
        patches.append({'address': hex(addr), 'old': hex(old), 'new': hex(new), 'reason': reason})

    patch(0xc0a874ac, mov16(0x1cc4), mov16(reserve_end & 0xffff), 'extend memblock reserve end, low half')
    patch(0xc0a874b4, mov16(0xc0d6, True), mov16(reserve_end >> 16, True), 'extend memblock reserve end, high half')
    patch(initcall, int(layout['binder_init'], 16), payload_meta['entry'], f'{mode} initcall entry')

    # Pad to append_base, append payload, pad to reserve_end
    image += bytes(append_base - BASE - len(image)) + blob
    image += bytes(reserve_end - BASE - len(image))
    assert len(image) == reserve_end - BASE
    (HERE / f'{mode}-extended-Image.bin').write_bytes(bytes(image))

    # 2. Recompress with XZ (FILTER_ARM + FILTER_LZMA2, CRC32) & relocate decoder
    oldz = original[512:]
    xz_start = int(layout['xz_start'], 16)
    oldtail = int(layout['old_xz_tail'], 16)
    dec = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    assert len(dec.decompress(oldz[xz_start:])) == orig_img_len
    assert len(oldz) - len(dec.unused_data) == oldtail

    filters = [{'id': lzma.FILTER_ARM}, {'id': lzma.FILTER_LZMA2, 'dict_size': 32 << 20, 'preset': 9 | lzma.PRESET_EXTREME}]
    compressed = lzma.compress(bytes(image), format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32, filters=filters)
    delta = max(0, align(len(compressed) - (oldtail - xz_start), 16))
    prefix = bytearray(oldz[:xz_start])
    tail = bytearray(oldz[oldtail:])
    assert len(tail) == 60

    relocs = []
    # Prefix pointers
    expected_prefix = {int(k, 16): int(v, 16) for k, v in layout['prefix_pointers'].items()}
    upper = len(oldz) + 0x4000
    found_prefix = {
        i: struct.unpack_from('<I', prefix, i)[0]
        for i in range(0, len(prefix), 4)
        if oldtail <= struct.unpack_from('<I', prefix, i)[0] <= upper
    }
    assert found_prefix == expected_prefix, (found_prefix, expected_prefix)
    for off, val in expected_prefix.items():
        struct.pack_into('<I', prefix, off, val + delta)
        relocs.append({'offset': hex(off), 'old': hex(val), 'new': hex(val + delta), 'region': 'decoder'})

    # PIC GOT-base literals
    for ref in layout['pic_refs']:
        off = int(ref['literal'], 16)
        val = int(ref['value'], 16)
        assert struct.unpack_from('<I', prefix, off)[0] == val
        struct.pack_into('<I', prefix, off, val + delta)
        relocs.append({'offset': hex(off), 'old': hex(val), 'new': hex(val + delta), 'region': 'PIC GOT base'})

    # Tail uncompressed size + GOT entries
    assert struct.unpack_from('<I', tail, 0)[0] == orig_img_len
    struct.pack_into('<I', tail, 0, len(image))
    for off in range(16, 56, 4):
        val = struct.unpack_from('<I', tail, off)[0]
        if val in (xz_start, 0x930):
            continue
        assert oldtail <= val <= upper, (hex(off), hex(val))
        struct.pack_into('<I', tail, off, val + delta)
        relocs.append({'offset': hex(oldtail + off), 'old': hex(val), 'new': hex(val + delta), 'region': 'GOT'})

    padding = oldtail + delta - xz_start - len(compressed)
    assert padding >= 0
    zimage = bytes(prefix) + compressed + bytes(padding) + bytes(tail)
    assert len(zimage) == len(oldz) + delta
    assert struct.unpack_from('<I', zimage, 0x2c)[0] == len(zimage)

    vdec = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    assert vdec.decompress(zimage[xz_start:]) == bytes(image)
    assert len(vdec.unused_data) == padding + 60
    assert struct.unpack_from('<I', zimage, oldtail + delta)[0] == len(image)

    mtk = bytearray(original[:512])
    struct.pack_into('<I', mtk, 4, len(zimage))
    new_kernel = bytes(mtk) + zimage

    # 3. Build slim auto-fallback ramdisk
    ramdisk, rd_gz_len, n_entries, entries = build_slim_ramdisk(mode, rd_wrap)

    # 4. Pack BOOTIMG (<= 6 MiB)
    new_hdr = bytearray(hdr)
    struct.pack_into('<I', new_hdr, 8, len(new_kernel))
    struct.pack_into('<I', new_hdr, 16, len(ramdisk))
    enc_cmd = CMDLINE.encode('ascii')
    new_hdr[64:576] = enc_cmd + b'\x00' * (512 - len(enc_cmd))
    new_hdr[608:1632] = b'\x00' * 1024
    bootid = hashlib.sha1(
        new_kernel + struct.pack('<I', len(new_kernel)) + ramdisk + struct.pack('<I', len(ramdisk)) + struct.pack('<I', 0)
    ).digest()
    new_hdr[576:608] = bootid + b'\x00' * 12

    unpadded = bytes(new_hdr) + new_kernel + b'\x00' * (align(len(new_kernel), len(new_hdr)) - len(new_kernel)) + ramdisk
    print(f'[{mode}] kernel={len(new_kernel):,} B, ramdisk={len(ramdisk):,} B (gz={rd_gz_len:,}), unpadded={len(unpadded):,} B / {BOOTIMG_LIMIT:,} B (spare={BOOTIMG_LIMIT - len(unpadded):,} B), delta={delta}')
    assert len(unpadded) <= BOOTIMG_LIMIT, f'OVERFLOW: {len(unpadded)} > {BOOTIMG_LIMIT}'

    final_img = unpadded + b'\x00' * (BOOTIMG_LIMIT - len(unpadded))
    fname = 'boot_d60_probe.img' if mode == 'probe' else 'boot_d60_binder_safe.img'
    dest = OUT_DIR / fname
    dest.write_bytes(final_img)

    # Independent readback
    vh, vk, vw, vr = read_boot(dest)
    assert vk == new_kernel and vw + vr == ramdisk
    reread = unpack_cpio(gzip.decompress(vr))
    assert reread.keys() == entries.keys()

    report = {
        'image': str(dest),
        'sha256': hashlib.sha256(final_img).hexdigest(),
        'bytes': len(final_img),
        'unpadded_bytes': len(unpadded),
        'spare_bytes': BOOTIMG_LIMIT - len(unpadded),
        'mode': mode,
        'stock_kernel_sha256': layout['stock_kernel_sha256'],
        'kernel_bytes': len(new_kernel),
        'kernel_sha256': hashlib.sha256(new_kernel).hexdigest(),
        'ramdisk_gz_bytes': rd_gz_len,
        'ramdisk_entries': n_entries,
        'automatic_cache_fallback': True,
        'reserve_end': hex(reserve_end),
        'xz_start': hex(xz_start),
        'old_xz_tail': hex(oldtail),
        'compressed_bytes': len(compressed),
        'compressed_tail_shift': delta,
        'stock_patches': patches,
        'decoder_relocations': relocs,
        'decompression_roundtrip': True,
        'hardware_tested': False,
    }
    dest.with_suffix('.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('image', 'sha256', 'unpadded_bytes', 'spare_bytes', 'compressed_bytes', 'compressed_tail_shift')}, indent=2))


if __name__ == '__main__':
    main()
