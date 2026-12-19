"""Build a safe, full-booting Android 5.0.2 Root ADB BOOTIMG.img for 好记星 D60.

Strictly read-only on stock D60 backup, D60 Pro backup, and E:\\M8.
Keeps D60's stock kernel bit-for-bit unchanged (3,704,880 bytes incl. 512B MTK header).
"""
from pathlib import Path
import gzip
import hashlib
import json
import re
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

D60_ROOT = Path(r'E:\好记星D60')
STOCK_DIR = D60_ROOT / 'GeekFlashTool_Readback_20261218215447921'
STOCK_BOOT = STOCK_DIR / 'BOOTIMG.img'
STOCK_SCATTER = STOCK_DIR / 'MT6582_Android_scatter.txt'
M8_RESCUE_BOOT = Path(r'E:\M8\out\rescue\BOOTIMG_v5_2_ROOT_ADB.img')

OUT_DIR = D60_ROOT / 'out' / 'boot_root_adb'
OUT_BOOT = OUT_DIR / 'BOOTIMG.img'
OUT_SCATTER = OUT_DIR / 'MT6582_Android_scatter.txt'
OUT_VALIDATION = OUT_DIR / 'BUILD_VALIDATION.json'
OUT_SHA256 = OUT_DIR / 'SHA256SUMS.txt'

BOOTIMG_PARTITION_SIZE = 6 * 1024 * 1024  # 6,291,456 bytes
MTK_MAGIC = b'\x88\x16\x88\x58'
CMDLINE = 'security=selinux androidboot.selinux=permissive selinux=1 enforcing=0'


def align(n: int, a: int = 4) -> int:
    return (n + a - 1) // a * a


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_boot(path: Path):
    d = path.read_bytes()
    assert d[:8] == b'ANDROID!', f'Bad magic in {path}'
    ks = struct.unpack_from('<I', d, 8)[0]
    rs = struct.unpack_from('<I', d, 16)[0]
    ss = struct.unpack_from('<I', d, 24)[0]
    page = struct.unpack_from('<I', d, 36)[0]
    dt_sz = struct.unpack_from('<I', d, 40)[0]
    assert ss == 0, f'Unexpected second_size={ss}'
    assert dt_sz == 0, f'Unexpected dt_size={dt_sz}'
    roff = page + align(ks, page)
    rd = d[roff:roff + rs]
    wrapper = rd[:512] if rd.startswith(MTK_MAGIC) else None
    payload = rd[512:] if wrapper else rd
    return d[:page], d[page:page + ks], wrapper, payload, len(d)


def unpack_cpio(data: bytes) -> dict:
    entries = {}
    pos = 0
    while pos < len(data):
        assert data[pos:pos + 6] in (b'070701', b'070702'), f'Bad cpio magic at {hex(pos)}'
        fields = [int(data[pos + 6 + i * 8:pos + 14 + i * 8], 16) for i in range(13)]
        ns, sz = fields[11], fields[6]
        name = data[pos + 110:pos + 110 + ns - 1].decode('utf-8')
        pos = align(pos + 110 + ns)
        body = data[pos:pos + sz]
        pos = align(pos + sz)
        if name == 'TRAILER!!!':
            break
        key = name.removeprefix('./').lstrip('/')
        entries[key] = (fields, body)
    return entries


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


def replace_once(text: str, old: str, new: str, label: str) -> str:
    cnt = text.count(old)
    assert cnt == 1, f'Expected exact 1 occurrence for {label}, found {cnt}'
    return text.replace(old, new, 1)


def patch_default_prop(raw: bytes) -> bytes:
    txt = raw.decode('utf-8')
    newline = '\r\n' if '\r\n' in txt else '\n'
    overrides = {
        'ro.adb.secure': '0',
        'ro.secure': '0',
        'ro.debuggable': '1',
        'ro.sys.adb.disabled': 'false',
        'persist.sys.usb.config': 'mtp,adb',
        'persist.service.adb.enable': '1',
        'service.adb.root': '1',
    }
    seen = set()
    out_lines = []
    for line in txt.splitlines():
        m = re.match(r'^([A-Za-z0-9._-]+)\s*=', line)
        if m and m.group(1) in overrides:
            key = m.group(1)
            out_lines.append(f'{key}={overrides[key]}')
            seen.add(key)
        else:
            out_lines.append(line)
    for key, val in overrides.items():
        if key not in seen:
            out_lines.append(f'{key}={val}')
    return (newline.join(out_lines) + newline).encode('utf-8')


def patch_init_rc(raw: bytes) -> bytes:
    txt = raw.decode('utf-8')
    nl = '\r\n' if '\r\n' in txt else '\n'
    txt_n = txt.replace('\r\n', '\n')

    # 1. Replace service adbd (remove --root_seclabel and seclabel)
    old_adbd = (
        'service adbd /sbin/adbd --root_seclabel=u:r:su:s0\n'
        '    class core\n'
        '    socket adbd stream 660 system system\n'
        '    disabled\n'
        '    seclabel u:r:adbd:s0\n'
    )
    new_adbd = (
        'service adbd /sbin/adbd\n'
        '    class core\n'
        '    socket adbd stream 660 system system\n'
        '    disabled\n'
    )
    if 'on property:service.adb.root=1' not in txt_n:
        new_adbd += '\non property:service.adb.root=1\n    restart adbd\n'
    txt_n = replace_once(txt_n, old_adbd, new_adbd, 'init.rc service adbd')

    # 2. Force SELinux permissive in on post-fs
    old_post_fs = '    mount rootfs rootfs / shared rec\n'
    new_post_fs = '    mount rootfs rootfs / shared rec\n    write /sys/fs/selinux/enforce 0\n'
    txt_n = replace_once(txt_n, old_post_fs, new_post_fs, 'init.rc on post-fs selinux permissive')

    # 3. Set service.adb.root=1 in on boot
    old_boot = 'on boot\n    # basic network init\n'
    new_boot = 'on boot\n    setprop service.adb.root 1\n    # basic network init\n'
    txt_n = replace_once(txt_n, old_boot, new_boot, 'init.rc on boot service.adb.root')

    return txt_n.replace('\n', nl).encode('utf-8')


def patch_init_mt6582_usb_rc(raw: bytes) -> bytes:
    txt = raw.decode('utf-8')
    nl = '\r\n' if '\r\n' in txt else '\n'
    t = txt.replace('\r\n', '\n')

    # 1. Early ADB fallback in on boot
    t = replace_once(
        t,
        '    write /sys/class/android_usb/android0/f_rndis/vendorID ${sys.usb.vid}\n',
        (
            '    write /sys/class/android_usb/android0/f_rndis/vendorID ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 201C\n'
            '    write /sys/class/android_usb/android0/functions adb\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    start adbd\n'
        ),
        'usb.rc on boot early adb',
    )

    # 2. mtp -> mtp,adb (idProduct 2008 -> 201D)
    t = replace_once(
        t,
        (
            'on property:sys.usb.config=mtp\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 2008\n'
            '    write /sys/class/android_usb/android0/functions ${sys.usb.config}\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        (
            'on property:sys.usb.config=mtp\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 201D\n'
            '    write /sys/class/android_usb/android0/functions mtp,adb\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    start adbd\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        'usb.rc mtp',
    )

    # 3. mass_storage -> mass_storage,adb (idProduct 2002 -> 2003)
    t = replace_once(
        t,
        (
            'on property:sys.usb.config=mass_storage\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 2002\n'
            '    write /sys/class/android_usb/android0/functions ${sys.usb.config}\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        (
            'on property:sys.usb.config=mass_storage\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 2003\n'
            '    write /sys/class/android_usb/android0/functions mass_storage,adb\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    start adbd\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        'usb.rc mass_storage',
    )

    # 4. mtp,mass_storage -> mtp,mass_storage,adb (idProduct 2016 -> 2017)
    t = replace_once(
        t,
        (
            'on property:sys.usb.config=mtp,mass_storage\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 2016\n'
            '    write /sys/class/android_usb/android0/functions ${sys.usb.config}\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        (
            'on property:sys.usb.config=mtp,mass_storage\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 2017\n'
            '    write /sys/class/android_usb/android0/functions mtp,mass_storage,adb\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    start adbd\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        'usb.rc mtp,mass_storage',
    )

    # 5. ptp -> ptp,adb (idProduct 200B -> 200C)
    t = replace_once(
        t,
        (
            'on property:sys.usb.config=ptp\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 200B\n'
            '    write /sys/class/android_usb/android0/functions ${sys.usb.config}\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        (
            'on property:sys.usb.config=ptp\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 200C\n'
            '    write /sys/class/android_usb/android0/functions ptp,adb\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    start adbd\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        'usb.rc ptp',
    )

    # 6. bicr -> mass_storage,adb (idProduct 2002 -> 2003)
    t = replace_once(
        t,
        (
            'on property:sys.usb.config=bicr\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 2002\n'
            '    write /sys/class/android_usb/android0/functions mass_storage\n'
            '    write /sys/class/android_usb/android0/f_mass_storage/bicr 1\n'
            '    write /sys/class/android_usb/android0/f_mass_storage/lun/file "/dev/block/loop0"\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        (
            'on property:sys.usb.config=bicr\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 2003\n'
            '    write /sys/class/android_usb/android0/functions mass_storage,adb\n'
            '    write /sys/class/android_usb/android0/f_mass_storage/bicr 1\n'
            '    write /sys/class/android_usb/android0/f_mass_storage/lun/file "/dev/block/loop0"\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    start adbd\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        'usb.rc bicr',
    )

    # 7. charging -> keep USB data alive with adb instead of cmode 2
    t = replace_once(
        t,
        (
            'on property:sys.usb.config=charging\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
            '    setprop sys.usb.charging yes\n'
        ),
        (
            'on property:sys.usb.config=charging\n'
            '    write /sys/class/android_usb/android0/enable 0\n'
            '    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n'
            '    write /sys/class/android_usb/android0/idProduct 201C\n'
            '    write /sys/class/android_usb/android0/functions adb\n'
            '    write /sys/class/android_usb/android0/enable 1\n'
            '    start adbd\n'
            '    setprop sys.usb.state ${sys.usb.config}\n'
        ),
        'usb.rc charging',
    )

    return t.replace('\n', nl).encode('utf-8')


def build_safe_scatter(src: Path, dst: Path) -> dict:
    raw = src.read_text(encoding='utf-8')
    nl = '\r\n' if '\r\n' in raw else '\n'
    parts = re.split(r'(?m)^(?=- partition_index:)', raw)
    header = parts[0]
    blocks = parts[1:]
    assert len(blocks) == 19, f'Expected 19 partitions, got {len(blocks)}'

    out_blocks = []
    enabled = []
    for blk in blocks:
        m_name = re.search(r'(?m)^  partition_name:\s*(\S+)\s*$', blk)
        assert m_name, f'Missing partition_name in block:\n{blk}'
        pname = m_name.group(1)
        if pname == 'BOOTIMG':
            blk_new, c1 = re.subn(r'(?m)^(  is_download:\s*)\S+', r'\1true', blk)
            blk_new, c2 = re.subn(r'(?m)^(  file_name:\s*)\S+', r'\1BOOTIMG.img', blk_new)
            assert c1 == 1 and c2 == 1
            enabled.append(pname)
        else:
            blk_new, c1 = re.subn(r'(?m)^(  is_download:\s*)\S+', r'\1false', blk)
            assert c1 == 1
        out_blocks.append(blk_new)

    assert enabled == ['BOOTIMG'], f'Unexpected enabled partitions: {enabled}'
    final_text = header + ''.join(out_blocks)
    dst.write_bytes(final_text.replace('\r\n', '\n').replace('\n', nl).encode('utf-8'))

    # Independent readback check
    check_text = dst.read_text(encoding='utf-8')
    c_parts = re.split(r'(?m)^(?=- partition_index:)', check_text)[1:]
    assert len(c_parts) == 19
    c_enabled = []
    for b in c_parts:
        pn = re.search(r'(?m)^  partition_name:\s*(\S+)\s*$', b).group(1)
        dl = re.search(r'(?m)^  is_download:\s*(\S+)\s*$', b).group(1)
        if dl == 'true':
            c_enabled.append(pn)
    assert c_enabled == ['BOOTIMG'], f'Scatter verify failed: {c_enabled}'
    return {'partitions': len(c_parts), 'enabled_downloads': c_enabled}


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Read stock D60 boot image
    hdr, kernel, wrapper, stock_rd_gz, stock_total = read_boot(STOCK_BOOT)
    assert stock_total == BOOTIMG_PARTITION_SIZE
    assert len(hdr) == 2048
    assert len(kernel) == 3704880
    assert wrapper is not None and len(wrapper) == 512
    assert struct.unpack_from('<I', wrapper, 4)[0] == len(stock_rd_gz)

    stock_entries = unpack_cpio(gzip.decompress(stock_rd_gz))
    stock_entry_names = set(stock_entries.keys())

    # 2. Extract proven root adbd & busybox from M8 rescue boot image
    _, _, _, m8_rd_gz, _ = read_boot(M8_RESCUE_BOOT)
    m8_entries = unpack_cpio(gzip.decompress(m8_rd_gz))
    m8_adbd_data = m8_entries['sbin/adbd'][1]
    m8_busybox_data = m8_entries['sbin/busybox'][1]
    assert len(m8_adbd_data) == 309844, f'Unexpected M8 adbd size: {len(m8_adbd_data)}'
    assert len(m8_busybox_data) == 1152216, f'Unexpected M8 busybox size: {len(m8_busybox_data)}'
    assert m8_adbd_data[:4] == b'\x7fELF' and m8_busybox_data[:4] == b'\x7fELF'

    # 3. Apply surgical edits while preserving every other stock entry & metadata
    entries = {}
    for k, (fields, body) in stock_entries.items():
        entries[k] = (list(fields), body)

    # Replace sbin/adbd (keep mode 0o100755)
    adbd_fields = list(entries['sbin/adbd'][0])
    adbd_fields[1] = 0o100755
    entries['sbin/adbd'] = (adbd_fields, m8_adbd_data)

    # Add sbin/busybox (mode 0o100755, uid=0, gid=0)
    bb_fields = [0, 0o100755, 0, 0, 1, 0, len(m8_busybox_data), 0, 0, 0, 0, 0, 0]
    entries['sbin/busybox'] = (bb_fields, m8_busybox_data)

    # Patch default.prop, init.rc, init.mt6582.usb.rc
    entries['default.prop'] = (entries['default.prop'][0], patch_default_prop(entries['default.prop'][1]))
    entries['init.rc'] = (entries['init.rc'][0], patch_init_rc(entries['init.rc'][1]))
    entries['init.mt6582.usb.rc'] = (
        entries['init.mt6582.usb.rc'][0],
        patch_init_mt6582_usb_rc(entries['init.mt6582.usb.rc'][1]),
    )

    # 4. Pack ramdisk & check 6 MiB limit
    cpio_bytes = pack_cpio(entries)
    rd_gz = gzip.compress(cpio_bytes, compresslevel=9, mtime=0)
    new_wrapper = bytearray(wrapper)
    struct.pack_into('<I', new_wrapper, 4, len(rd_gz))
    new_rd = bytes(new_wrapper) + rd_gz

    new_hdr = bytearray(hdr)
    struct.pack_into('<I', new_hdr, 16, len(new_rd))
    enc_cmd = CMDLINE.encode('ascii')
    assert len(enc_cmd) < 512
    new_hdr[64:576] = enc_cmd + b'\x00' * (512 - len(enc_cmd))
    new_hdr[608:1632] = b'\x00' * 1024
    bootid = hashlib.sha1(
        kernel + struct.pack('<I', len(kernel)) + new_rd + struct.pack('<I', len(new_rd)) + struct.pack('<I', 0)
    ).digest()
    new_hdr[576:608] = bootid + b'\x00' * 12

    page = len(new_hdr)
    unpadded = bytes(new_hdr) + kernel + b'\x00' * (align(len(kernel), page) - len(kernel)) + new_rd
    unpadded_size = len(unpadded)
    print(f'Unpadded BOOTIMG size: {unpadded_size:,} bytes ({unpadded_size / 1048576:.3f} MiB) / limit {BOOTIMG_PARTITION_SIZE:,} bytes ({BOOTIMG_PARTITION_SIZE - unpadded_size:,} bytes spare)')
    assert unpadded_size <= BOOTIMG_PARTITION_SIZE, f'OVERFLOW: {unpadded_size} > {BOOTIMG_PARTITION_SIZE}'

    final_img = unpadded + b'\x00' * (BOOTIMG_PARTITION_SIZE - unpadded_size)
    OUT_BOOT.write_bytes(final_img)

    # 5. Independent readback verification of final BOOTIMG.img
    vhdr, vkern, vwrap, vrd_gz, vtotal = read_boot(OUT_BOOT)
    assert vtotal == BOOTIMG_PARTITION_SIZE
    assert vkern == kernel, 'Kernel mismatch!'
    assert sha256_bytes(vkern) == sha256_bytes(kernel)
    assert struct.unpack_from('<I', vwrap, 4)[0] == len(vrd_gz)
    assert struct.unpack_from('<I', vhdr, 16)[0] == len(vrd_gz) + 512
    assert vhdr[64:576].rstrip(b'\x00').decode('ascii') == CMDLINE

    ventries = unpack_cpio(gzip.decompress(vrd_gz))
    assert ventries.keys() == entries.keys()
    assert stock_entry_names.issubset(ventries.keys())
    for k in entries:
        assert ventries[k][1] == entries[k][1], f'Content mismatch for {k}'
    assert ventries['sbin/adbd'][0][1] == 0o100755
    assert ventries['sbin/busybox'][0][1] == 0o100755
    assert ventries['sbin/adbd'][1] == m8_adbd_data
    assert ventries['sbin/busybox'][1] == m8_busybox_data

    v_def = ventries['default.prop'][1].decode('utf-8')
    for expected in [
        'ro.adb.secure=0',
        'ro.secure=0',
        'ro.debuggable=1',
        'ro.sys.adb.disabled=false',
        'persist.sys.usb.config=mtp,adb',
        'persist.service.adb.enable=1',
        'service.adb.root=1',
    ]:
        assert expected in v_def, f'Missing in default.prop: {expected}'

    v_init = ventries['init.rc'][1].decode('utf-8')
    assert '--root_seclabel' not in v_init
    assert 'seclabel u:r:adbd:s0' not in v_init
    assert 'service adbd /sbin/adbd\n' in v_init.replace('\r\n', '\n')
    assert 'write /sys/fs/selinux/enforce 0' in v_init
    assert 'setprop service.adb.root 1' in v_init
    assert 'on property:service.adb.root=1' in v_init

    v_usb = ventries['init.mt6582.usb.rc'][1].decode('utf-8').replace('\r\n', '\n')
    for check in [
        'on property:sys.usb.config=mtp\n    write /sys/class/android_usb/android0/enable 0\n    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n    write /sys/class/android_usb/android0/idProduct 201D\n    write /sys/class/android_usb/android0/functions mtp,adb\n    write /sys/class/android_usb/android0/enable 1\n    start adbd',
        'on property:sys.usb.config=mass_storage\n    write /sys/class/android_usb/android0/enable 0\n    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n    write /sys/class/android_usb/android0/idProduct 2003\n    write /sys/class/android_usb/android0/functions mass_storage,adb\n    write /sys/class/android_usb/android0/enable 1\n    start adbd',
        'on property:sys.usb.config=mtp,mass_storage\n    write /sys/class/android_usb/android0/enable 0\n    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n    write /sys/class/android_usb/android0/idProduct 2017\n    write /sys/class/android_usb/android0/functions mtp,mass_storage,adb\n    write /sys/class/android_usb/android0/enable 1\n    start adbd',
        'on property:sys.usb.config=ptp\n    write /sys/class/android_usb/android0/enable 0\n    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n    write /sys/class/android_usb/android0/idProduct 200C\n    write /sys/class/android_usb/android0/functions ptp,adb\n    write /sys/class/android_usb/android0/enable 1\n    start adbd',
        'on property:sys.usb.config=bicr\n    write /sys/class/android_usb/android0/enable 0\n    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n    write /sys/class/android_usb/android0/idProduct 2003\n    write /sys/class/android_usb/android0/functions mass_storage,adb',
        'on property:sys.usb.config=charging\n    write /sys/class/android_usb/android0/enable 0\n    write /sys/class/android_usb/android0/idVendor ${sys.usb.vid}\n    write /sys/class/android_usb/android0/idProduct 201C\n    write /sys/class/android_usb/android0/functions adb\n    write /sys/class/android_usb/android0/enable 1\n    start adbd',
    ]:
        assert check in v_usb, f'USB patch verification failed:\n{check}'
    assert 'setprop sys.usb.charging yes' not in v_usb

    # 6. Build safe single-partition scatter
    scatter_info = build_safe_scatter(STOCK_SCATTER, OUT_SCATTER)

    # 7. Write validation metadata and SHA256SUMS.txt
    boot_sha = sha256_bytes(final_img)
    scatter_sha = sha256_bytes(OUT_SCATTER.read_bytes())
    stock_boot_sha = sha256_bytes(STOCK_BOOT.read_bytes())
    val = {
        'target': 'Haojixing D60 (MT6582, j62, Android 5.0.2)',
        'bootimg_file': str(OUT_BOOT),
        'bootimg_bytes': vtotal,
        'bootimg_unpadded_bytes': unpadded_size,
        'bootimg_spare_bytes': BOOTIMG_PARTITION_SIZE - unpadded_size,
        'bootimg_sha256': boot_sha,
        'stock_bootimg_sha256': stock_boot_sha,
        'kernel_bytes': len(vkern),
        'kernel_sha256': sha256_bytes(vkern),
        'kernel_unchanged': True,
        'stock_ramdisk_gz_bytes': len(stock_rd_gz),
        'new_ramdisk_gz_bytes': len(vrd_gz),
        'new_ramdisk_with_mtk_hdr_bytes': len(vrd_gz) + 512,
        'cpio_entries_stock': len(stock_entries),
        'cpio_entries_new': len(ventries),
        'adbd_source': str(M8_RESCUE_BOOT),
        'adbd_bytes': len(m8_adbd_data),
        'adbd_sha256': sha256_bytes(m8_adbd_data),
        'busybox_bytes': len(m8_busybox_data),
        'busybox_sha256': sha256_bytes(m8_busybox_data),
        'cmdline': CMDLINE,
        'scatter_file': str(OUT_SCATTER),
        'scatter_sha256': scatter_sha,
        'scatter_check': scatter_info,
        'independent_readback_passed': True,
        'hardware_tested': False,
    }
    OUT_VALIDATION.write_text(json.dumps(val, indent=2, ensure_ascii=False), encoding='utf-8')
    OUT_SHA256.write_text(
        f'{boot_sha}  BOOTIMG.img\n'
        f'{scatter_sha}  MT6582_Android_scatter.txt\n',
        encoding='utf-8',
    )
    print(json.dumps(val, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
