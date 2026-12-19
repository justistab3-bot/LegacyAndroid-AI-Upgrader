"""Full transitive ELF dependency and symbol diff audit for D60 Camera HAL1 on Oreo 8.1."""
from pathlib import Path
from elftools.elf.elffile import ELFFile
import json
import subprocess
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

D60_SYS_IMG = r'E:\好记星D60\GeekFlashTool_Readback_20261218215447921\ANDROID.img'
OREO_LIB_DIR = Path(r'E:\M8\donor\sys_sprout\lib')
OREO_VENDOR_LIB_DIR = Path(r'E:\M8\donor\sys_sprout\vendor\lib')
HERE = Path(r'E:\好记星D60\work\oreo')
STOCK_CAM_DIR = HERE / 'stock_cam_libs'
STOCK_CAM_DIR.mkdir(parents=True, exist_ok=True)
STOCK_ALL_DIR = HERE / 'stock_all_libs_tmp'
STOCK_ALL_DIR.mkdir(parents=True, exist_ok=True)

# Standard Android/Oreo core libs that MUST come from Oreo /system/lib (never replaced by Android 5 versions)
OREO_CORE = {
    'libc.so', 'libm.so', 'libdl.so', 'liblog.so', 'libz.so', 'libstdc++.so', 'libc++.so',
    'libutils.so', 'libcutils.so', 'libbinder.so', 'libui.so', 'libgui.so', 'libhardware.so',
    'libhardware_legacy.so', 'libcamera_client.so', 'libcamera_metadata.so', 'libion.so',
    'libnativewindow.so', 'libvndksupport.so', 'libhidlbase.so', 'libhidltransport.so',
    'libsync.so', 'libbase.so', 'libbacktrace.so', 'libunwind.so', 'libjpeg.so',
    'libexpat.so', 'libskia.so', 'libEGL.so', 'libGLESv1_CM.so', 'libGLESv2.so',
    'libmedia.so', 'libstagefright.so', 'libstagefright_foundation.so', 'libnetutils.so',
    'libpixelflinger.so', 'libsonivox.so', 'libcrypto.so', 'libssl.so',
}


def elf_info(path: Path):
    with path.open('rb') as f:
        ef = ELFFile(f)
        needed = []
        dyn = ef.get_section_by_name('.dynamic')
        if dyn:
            for t in dyn.iter_tags():
                if t.entry.d_tag == 'DT_NEEDED':
                    needed.append(t.needed)
        dynsym = ef.get_section_by_name('.dynsym')
        defined = set()
        undef = set()
        undef_weak = set()
        if dynsym:
            for s in dynsym.iter_symbols():
                if not s.name:
                    continue
                sh = s.entry.st_shndx
                bind = s.entry.st_info.bind
                if sh == 'SHN_UNDEF':
                    if bind == 'STB_WEAK':
                        undef_weak.add(s.name)
                    else:
                        undef.add(s.name)
                else:
                    defined.add(s.name)
        return needed, defined, undef, undef_weak


def extract_stock_lib(name: str, is_hw: bool = False) -> Path:
    dest = STOCK_ALL_DIR / name
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    arc_path = f'lib\\hw\\{name}' if is_hw else f'lib\\{name}'
    subprocess.run(['7z', 'e', '-y', f'-o{STOCK_ALL_DIR}', D60_SYS_IMG, arc_path],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return dest if dest.exists() else None


def find_oreo_lib(name: str):
    for d in (OREO_LIB_DIR, OREO_VENDOR_LIB_DIR, OREO_VENDOR_LIB_DIR / 'hw', OREO_LIB_DIR / 'hw'):
        p = d / name
        if p.is_file():
            return p
    return None


def main():
    assert OREO_LIB_DIR.is_dir(), f'Missing {OREO_LIB_DIR}'

    # BFS transitive closure starting from D60 camera.mt6582.so
    root_so = extract_stock_lib('camera.mt6582.so', is_hw=True)
    assert root_so is not None, 'camera.mt6582.so not extracted'

    isolated = {}   # name -> Path (stock D60 MTK libs to put in /dev/d60-stock-cam)
    oreo_used = {}  # name -> Path (Oreo libs kept from /system/lib)
    not_found = set()
    queue = [('camera.mt6582.so', True)]
    visited = set()

    while queue:
        name, is_hw = queue.pop(0)
        if name in visited:
            continue
        visited.add(name)

        if name in OREO_CORE and not is_hw:
            op = find_oreo_lib(name)
            if op:
                oreo_used[name] = op
                # Also follow Oreo core lib DT_NEEDED? No, Oreo linker resolves those internally.
                continue

        sp = extract_stock_lib(name, is_hw=is_hw)
        if sp is None:
            op = find_oreo_lib(name)
            if op:
                oreo_used[name] = op
            else:
                not_found.add(name)
            continue

        # If not explicitly OREO_CORE, check if Oreo has it:
        # Isolate MTK/vendor libs not in Oreo, plus libstlport.so (Android 5 STL)
        op = find_oreo_lib(name)
        if op is not None and not is_hw and name not in ('libstlport.so', 'libdpframework.so', 'libion_mtk.so', 'libm4u.so', 'libgralloc_extra.so', 'libcamera_client_mtk.so'):
            # Prefer Oreo only if in OREO_CORE; otherwise check symbols below and keep isolated if MTK-specific
            pass
        isolated[name] = sp
        needed, _, _, _ = elf_info(sp)
        for dep in needed:
            if dep not in visited:
                queue.append((dep, False))

    # Build export sets
    oreo_exports = {}  # name -> set of symbols
    union_oreo_exports = set()
    for name, p in oreo_used.items():
        _, defs, _, _ = elf_info(p)
        oreo_exports[name] = defs
        union_oreo_exports |= defs

    # Also collect exports from all /system/lib/*.so in Oreo (in case transitive libs export a symbol)
    all_oreo_exports = set(union_oreo_exports)
    for p in OREO_LIB_DIR.glob('*.so'):
        if p.name not in oreo_exports:
            try:
                _, defs, _, _ = elf_info(p)
                all_oreo_exports |= defs
            except Exception:
                pass

    iso_exports = {}
    union_iso_exports = set()
    iso_undefs = {}
    for name, p in sorted(isolated.items()):
        needed, defs, undef, undef_w = elf_info(p)
        iso_exports[name] = defs
        union_iso_exports |= defs
        iso_undefs[name] = (needed, sorted(undef), sorted(undef_w))

    # Missing strong symbols across ALL isolated libs
    missing_by_sym = {}
    for name, (needed, undef, _) in sorted(iso_undefs.items()):
        for sym in undef:
            if sym not in union_iso_exports and sym not in all_oreo_exports:
                missing_by_sym.setdefault(sym, []).append(name)

    # Also check symbols present in some OTHER Oreo lib not in direct DT_NEEDED
    indirect_oreo = {}
    for name, (needed, undef, _) in sorted(iso_undefs.items()):
        for sym in undef:
            if sym not in union_iso_exports and sym not in union_oreo_exports and sym in all_oreo_exports:
                indirect_oreo.setdefault(sym, []).append(name)

    # Overlap: isolated libs that also exist in Oreo
    overlap = sorted(n for n in isolated if find_oreo_lib(n) is not None)

    result = {
        'isolated_count': len(isolated),
        'isolated_libs': sorted(isolated.keys()),
        'isolated_total_bytes': sum(p.stat().st_size for p in isolated.values()),
        'oreo_core_used': sorted(oreo_used.keys()),
        'not_found': sorted(not_found),
        'overlap_with_oreo': overlap,
        'missing_symbol_count': len(missing_by_sym),
        'missing_symbols': {k: v for k, v in sorted(missing_by_sym.items())},
        'indirect_oreo_symbol_count': len(indirect_oreo),
        'indirect_oreo_symbols': {k: v for k, v in sorted(indirect_oreo.items())[:40]},
    }
    (HERE / 'camera_missing_symbols.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(f'Isolated libs ({len(isolated)}, {result["isolated_total_bytes"]/1048576:.2f} MiB):')
    print(' ', result['isolated_libs'])
    print(f'Oreo core used ({len(oreo_used)}):', result['oreo_core_used'])
    print(f'Not found:', result['not_found'])
    print(f'Overlap with Oreo:', overlap)
    print(f'\nMISSING STRONG SYMBOLS ({len(missing_by_sym)}):')
    for sym, users in sorted(missing_by_sym.items()):
        print(f'  {sym}  <- {users[:4]}')
    if indirect_oreo:
        print(f'\nINDIRECT OREO SYMBOLS (need DT_NEEDED/preload? {len(indirect_oreo)}):')
        for sym, users in sorted(indirect_oreo.items())[:25]:
            print(f'  {sym}  <- {users[:3]}')


if __name__ == '__main__':
    main()
