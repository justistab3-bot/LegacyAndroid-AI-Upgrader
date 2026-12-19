"""Build permanent cold-boot BOOTIMG.img and release folder E:\\好记星D60\\out\\D60_Oreo_8.1_Final\\."""
from pathlib import Path
import gzip
import hashlib
import json
import re
import shutil
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

D60_ROOT = Path(r'E:\好记星D60')
PERM = D60_ROOT / 'work' / 'permanent'
OUT = D60_ROOT / 'out' / 'D60_Oreo_8.1_Final'
OUT.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(D60_ROOT / 'work' / 'port_v6'))
from build_d60_append_image import read_boot, unpack_cpio, pack_cpio, put, align, BOOTIMG_LIMIT, CMDLINE

BASE_BOOT = D60_ROOT / 'out' / 'port_v6' / 'boot_d60_binder_safe.img'
RESCUE_BOOT = D60_ROOT / 'out' / 'boot_root_adb' / 'BOOTIMG.img'
STOCK_SCATTER = D60_ROOT / 'GeekFlashTool_Readback_20261218215447921' / 'MT6582_Android_scatter.txt'
EXPECTED_KERNEL_SHA = '34951b18f0e8219be0014de558114d0dffa457d0696202f2d8efb98c73a59c1b'


def main():
    # Normalize LF on all permanent scripts before packing
    for sh_file in PERM.glob('*.sh'):
        sh_file.write_bytes(sh_file.read_bytes().replace(b'\r\n', b'\n'))

    hdr, kernel, rd_wrap, rd_gz = read_boot(BASE_BOOT)
    ksha = hashlib.sha256(kernel).hexdigest()
    assert ksha == EXPECTED_KERNEL_SHA, f'Unexpected kernel sha256: {ksha}'
    assert rd_wrap is not None and len(rd_wrap) == 512

    entries = unpack_cpio(gzip.decompress(rd_gz))
    # Remove auto-fallback restore script completely
    assert 'sbin/restore-baseline.sh' in entries
    entries.pop('sbin/restore-baseline.sh')

    # Add permanent cold-boot launcher
    bootstrap_bytes = (PERM / 'd60_bootstrap.sh').read_bytes().replace(b'\r\n', b'\n')
    assert b'\r' not in bootstrap_bytes
    assert b'M8_FRAMEWORK_HOLD_SECONDS=0' in bootstrap_bytes
    assert b'restore-baseline' not in bootstrap_bytes
    put(entries, 'sbin/d60-bootstrap.sh', bootstrap_bytes, 0o100755)

    # Update default.prop
    props = entries['default.prop'][1].decode('utf-8')
    assert 'ro.product.model=D60-Binder-v6.2-Tmp' in props
    props = props.replace('ro.product.model=D60-Binder-v6.2-Tmp', 'ro.product.model=D60-Oreo-8.1')
    if 'ro.sf.lcd_density=' not in props:
        props = props.rstrip('\n') + '\nro.sf.lcd_density=160\n'
    else:
        props = re.sub(r'^ro\.sf\.lcd_density=.*$', 'ro.sf.lcd_density=160', props, flags=re.M)
    entries['default.prop'] = (list(entries['default.prop'][0]), props.encode('utf-8'))

    # Update init.rc
    rc = entries['init.rc'][1].decode('utf-8')
    assert 'start d60restore' in rc
    assert 'service d60restore ' in rc
    rc = rc.replace('    start d60restore\n', '')
    rc = rc.replace('D60-Binder-v6.2-Tmp', 'D60-Oreo-8.1')
    assert '    start adbd\n' in rc
    rc = rc.replace('    start adbd\n', '    start adbd\n    start d60-oreo\n', 1)
    idx = rc.index('service d60restore ')
    rc = rc[:idx] + (
        'service d60-oreo /sbin/busybox sh /sbin/d60-bootstrap.sh\n'
        '    class core\n'
        '    oneshot\n'
        '    disabled\n'
    )
    assert 'd60restore' not in rc and 'restore-baseline' not in rc
    entries['init.rc'] = (list(entries['init.rc'][0]), rc.encode('utf-8'))

    # Repack ramdisk & BOOTIMG
    new_gz = gzip.compress(pack_cpio(entries), compresslevel=9, mtime=0)
    new_wrap = bytearray(rd_wrap)
    struct.pack_into('<I', new_wrap, 4, len(new_gz))
    new_rd = bytes(new_wrap) + new_gz

    new_hdr = bytearray(hdr)
    struct.pack_into('<I', new_hdr, 8, len(kernel))
    struct.pack_into('<I', new_hdr, 16, len(new_rd))
    enc_cmd = CMDLINE.encode('ascii')
    new_hdr[64:576] = enc_cmd + b'\x00' * (512 - len(enc_cmd))
    new_hdr[608:1632] = b'\x00' * 1024
    bootid = hashlib.sha1(
        kernel + struct.pack('<I', len(kernel)) + new_rd + struct.pack('<I', len(new_rd)) + struct.pack('<I', 0)
    ).digest()
    new_hdr[576:608] = bootid + b'\x00' * 12

    unpadded = bytes(new_hdr) + kernel + b'\x00' * (align(len(kernel), len(new_hdr)) - len(kernel)) + new_rd
    assert len(unpadded) <= BOOTIMG_LIMIT, f'BOOTIMG overflow: {len(unpadded)} > {BOOTIMG_LIMIT}'
    final_boot = unpadded + b'\x00' * (BOOTIMG_LIMIT - len(unpadded))

    boot_path = OUT / 'BOOTIMG.img'
    boot_path.write_bytes(final_boot)

    # Independent readback verification
    vh, vk, vw, vr = read_boot(boot_path)
    assert vk == kernel
    assert hashlib.sha256(vk).hexdigest() == EXPECTED_KERNEL_SHA
    assert struct.unpack_from('<I', vw, 4)[0] == len(vr)
    assert vw + vr == new_rd
    v_entries = unpack_cpio(gzip.decompress(vr))
    assert v_entries.keys() == entries.keys()
    assert 'sbin/restore-baseline.sh' not in v_entries
    assert 'sbin/d60-bootstrap.sh' in v_entries
    assert v_entries['sbin/d60-bootstrap.sh'][1] == bootstrap_bytes
    assert b'M8_FRAMEWORK_HOLD_SECONDS=0' in v_entries['sbin/d60-bootstrap.sh'][1]
    assert b'start d60-oreo' in v_entries['init.rc'][1]
    assert b'd60restore' not in v_entries['init.rc'][1]
    assert b'ro.product.model=D60-Oreo-8.1' in v_entries['default.prop'][1]
    assert b'ro.sf.lcd_density=160' in v_entries['default.prop'][1]

    # Copy rescue boot image
    rescue_dst = OUT / 'RESCUE_BOOTIMG_ROOT_ADB.img'
    shutil.copy2(RESCUE_BOOT, rescue_dst)

    # Generate safe scatter (ONLY BOOTIMG downloaded by default!)
    scatter = STOCK_SCATTER.read_text(encoding='utf-8')
    blocks = re.split(r'(?=^- partition_index:)', scatter, flags=re.M)
    out_blocks = []
    for block in blocks:
        m = re.search(r'partition_name: (\S+)', block)
        if m:
            part = m.group(1)
            is_dl = 'true' if part == 'BOOTIMG' else 'false'
            fname = 'BOOTIMG.img' if part == 'BOOTIMG' else 'NONE'
            block = re.sub(r'is_download: (true|false)', f'is_download: {is_dl}', block)
            block = re.sub(r'file_name: \S+', f'file_name: {fname}', block)
        out_blocks.append(block)
    scatter_text = ''.join(out_blocks)
    (OUT / 'MT6582_Android_scatter.txt').write_text(scatter_text, encoding='utf-8', newline='\n')
    for block in out_blocks:
        m = re.search(r'partition_name: (\S+)', block)
        if not m:
            continue
        assert ('is_download: true' in block) == (m.group(1) == 'BOOTIMG'), m.group(1)

    # SHA256SUMS.txt & BUILD_VALIDATION.json
    files = {}
    for img in sorted(OUT.glob('*.img')):
        h = hashlib.sha256(img.read_bytes()).hexdigest()
        files[img.name] = {'bytes': img.stat().st_size, 'sha256': h}
    (OUT / 'SHA256SUMS.txt').write_text(
        ''.join(f"{v['sha256']}  {k}\n" for k, v in files.items()),
        encoding='utf-8', newline='\n'
    )

    report = {
        'version': 'D60 Oreo 8.1 Final',
        'boot_bytes': len(final_boot),
        'boot_unpadded_bytes': len(unpadded),
        'boot_spare_bytes': BOOTIMG_LIMIT - len(unpadded),
        'ramdisk_compressed_bytes': len(new_gz),
        'ramdisk_entries': len(entries),
        'kernel_sha256': EXPECTED_KERNEL_SHA,
        'kernel_identical_to_tested_v6_2': True,
        'structural_validation': True,
        'cold_boot_hardware_tested': False,
        'files': files,
    }
    (OUT / 'BUILD_VALIDATION.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(json.dumps(report, indent=2))
    print('STEP 3 VERIFIED OK')


if __name__ == '__main__':
    main()
