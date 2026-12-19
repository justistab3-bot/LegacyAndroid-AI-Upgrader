"""Install one audited D60 BOOTIMG with /cache rescue check, full readback, and auto-fallback verification."""
from pathlib import Path
import datetime
import hashlib
import json
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

D60_ROOT = Path(r'E:\好记星D60')
HERE = D60_ROOT / 'work' / 'port_v6'
OUT_DIR = D60_ROOT / 'out' / 'port_v6'
ADB = r'E:\M8\tools\platform-tools\adb.exe'
SERIAL = 'M60202407004231'
RESCUE_SHA = '08e560bace91ba089b011c5ae45f3b3885cfffe8e63df467082828906587d5f2'
BOOT_BYTES = 6 * 1024 * 1024


def main():
    mode = sys.argv[1]
    assert mode in ('probe', 'binder')
    fname = 'boot_d60_probe.img' if mode == 'probe' else 'boot_d60_binder_safe.img'
    image = OUT_DIR / fname
    info = json.loads(image.with_suffix('.json').read_text(encoding='utf-8'))
    emu = json.loads((HERE / f'{mode}-decoder-emulation.json').read_text(encoding='utf-8'))

    new_sha = hashlib.sha256(image.read_bytes()).hexdigest()
    assert image.stat().st_size == BOOT_BYTES
    assert new_sha == info['sha256'] == emu['image_sha256']
    assert emu['returned'] and emu['output_matches_entire_extended_image'] and not emu['errors']
    assert info['automatic_cache_fallback']

    if mode == 'binder':
        probe_hw = json.loads((HERE / 'probe-hardware.json').read_text(encoding='utf-8'))
        assert probe_hw['append_execution_verified'] and probe_hw['root_adb_after_reboot']
        b_emu = json.loads((HERE / 'binder-open-emulation.json').read_text(encoding='utf-8'))
        assert b_emu['passed']

    dest = HERE / 'device_logs' / datetime.datetime.now().strftime(f'%Y%m%d-%H%M%S-install-{mode}')
    dest.mkdir(parents=True, exist_ok=True)
    records = []

    def adb(*args, timeout=45, check=True):
        p = subprocess.run([ADB, '-s', SERIAL, *args], capture_output=True, timeout=timeout)
        records.append({
            'args': list(args),
            'rc': p.returncode,
            'output': (p.stdout + p.stderr).decode('utf-8', errors='replace'),
        })
        (dest / 'commands.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
        if check and p.returncode != 0:
            raise RuntimeError(f'adb failed: {records[-1]}')
        return p.stdout

    def sha_dev(path: str) -> str:
        out = adb('shell', f'/sbin/busybox sha256sum {path}').decode('utf-8', errors='replace').strip()
        assert out, f'Empty sha256sum for {path}'
        return out.split()[0]

    # Pre-flight checks
    assert b'uid=0' in adb('shell', 'id')
    boot_id_before = adb('shell', '/sbin/busybox cat /proc/sys/kernel/random/boot_id').strip()
    node = adb('shell', '/sbin/busybox ls -l /dev/bootimg')
    assert b'240,' in node and b' 9 ' in node, node
    assert sha_dev('/cache/d60_rescue_boot.img') == RESCUE_SHA, 'Rescue image on /cache missing or corrupted!'

    # Backup current /dev/bootimg (should be RESCUE_SHA)
    adb('shell', '/sbin/busybox dd if=/dev/bootimg of=/dev/d60-port-before.img bs=1048576 count=6')
    cur_sha = sha_dev('/dev/d60-port-before.img')
    assert cur_sha == RESCUE_SHA, f'Current /dev/bootimg is {cur_sha}, expected {RESCUE_SHA}'

    # Push & write candidate, then full readback verify
    adb('push', str(image), '/dev/d60-port-next.img')
    assert sha_dev('/dev/d60-port-next.img') == new_sha
    try:
        adb('shell', '/sbin/busybox dd if=/dev/d60-port-next.img of=/dev/bootimg bs=1048576 count=6')
        adb('shell', '/sbin/busybox sync')
        adb('shell', '/sbin/busybox dd if=/dev/bootimg of=/dev/d60-port-verify.img bs=1048576 count=6')
        assert sha_dev('/dev/d60-port-verify.img') == new_sha, 'BOOTIMG readback mismatch!'
    except Exception:
        adb('shell', '/sbin/busybox dd if=/dev/d60-port-before.img of=/dev/bootimg bs=1048576 count=6')
        adb('shell', '/sbin/busybox sync')
        raise

    print(f'[{mode}] BOOTIMG write + full readback verified: {new_sha}', flush=True)
    adb('shell', '/sbin/busybox reboot -f', check=False)

    # Wait for reboot -> new boot_id -> root ADB
    deadline = time.monotonic() + 150
    ready = False
    new_boot_id = b''
    while time.monotonic() < deadline:
        st = adb('get-state', timeout=8, check=False).strip()
        if st == b'device':
            ident = adb('shell', 'id', timeout=8, check=False)
            nb = adb('shell', '/sbin/busybox cat /proc/sys/kernel/random/boot_id', timeout=8, check=False).strip()
            if b'uid=0' in ident and nb and nb != boot_id_before:
                ready = True
                new_boot_id = nb
                break
        time.sleep(2)
    assert ready, 'Root ADB did not return within 150s; DO NOT perform another write!'

    # Wait for ramdisk automatic fallback restore to finish & verify /dev/bootimg
    fb = ''
    for _ in range(40):
        fb = adb('shell', '/sbin/busybox cat /dev/d60-fallback-restored', check=False).decode('utf-8', errors='replace').strip()
        if fb == RESCUE_SHA:
            break
        time.sleep(1)
    assert fb == RESCUE_SHA, f'Fallback restore did not complete! got={fb!r}'
    adb('shell', '/sbin/busybox dd if=/dev/bootimg of=/dev/d60-after-fallback.img bs=1048576 count=6')
    after_sha = sha_dev('/dev/d60-after-fallback.img')
    assert after_sha == RESCUE_SHA, f'On-disk /dev/bootimg after fallback mismatch: {after_sha}'

    kernel_log = adb('shell', 'dmesg')
    (dest / 'kernel.txt').write_bytes(kernel_log)
    misc_txt = adb('shell', '/sbin/busybox cat /proc/misc').decode('utf-8', errors='replace')
    (dest / 'misc.txt').write_text(misc_txt, encoding='utf-8')

    if mode == 'probe':
        node_dev = adb('shell', '/sbin/busybox cat /sys/class/misc/d60_append_probe/dev', check=False).decode('utf-8', errors='replace').strip()
        marker = b'D60_APPEND_PROBE_v6: entered reserved code marker=44363036' in kernel_log
        verified = marker or node_dev.startswith('10:')
    else:
        node_dev = ''
        has_binder = ' binder' in misc_txt and ' hwbinder' in misc_txt and ' vndbinder' in misc_txt
        marker = b'D60_BINDER_v6: registered binder,hwbinder,vndbinder' in kernel_log
        verified = has_binder

    result = {
        'mode': mode,
        'image_sha256': new_sha,
        'fallback_restored_sha256': after_sha,
        'logs': str(dest),
        'boot_id': new_boot_id.decode('utf-8', errors='replace'),
        'root_adb_after_reboot': ready,
        'append_execution_verified': verified,
        'dmesg_marker_seen': marker,
        'probe_device': node_dev,
        'misc_binder_lines': [l.strip() for l in misc_txt.splitlines() if 'binder' in l],
        'hardware_tested': True,
    }
    (HERE / f'{mode}-hardware.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2), flush=True)
    assert verified, f'{mode} verification failed!'


if __name__ == '__main__':
    main()
