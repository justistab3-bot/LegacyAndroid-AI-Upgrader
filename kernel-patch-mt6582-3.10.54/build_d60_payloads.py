"""Compile and link D60 append probe and multi-domain Binder payloads against live D60 kallsyms."""
from pathlib import Path
from elftools.elf.elffile import ELFFile
import hashlib
import json
import subprocess
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

D60_ROOT = Path(r'E:\好记星D60')
HERE = D60_ROOT / 'work' / 'port_v6'
SRC = HERE / 'src'
M8_REF = Path(r'E:\M8\work\port_v6\reference')
M8_BINDER_C = M8_REF / 'drivers' / 'staging' / 'android' / 'binder.c'
KALLSYMS = D60_ROOT / 'work' / 'live_baseline' / 'kallsyms.txt'

APPEND_BASE = 0xc0d62000  # aligned(_end=0xc0d61cc4, 0x1000)


def load_kallsyms() -> dict:
    syms = {}
    for line in KALLSYMS.read_text(encoding='utf-8').splitlines():
        p = line.split()
        if len(p) >= 3 and p[0] != '00000000':
            syms.setdefault(p[2], int(p[0], 16))
    return syms


def adapt_binder_source():
    s = M8_BINDER_C.read_text(encoding='utf-8')
    changes = []

    def rep(old, new, expected=None):
        nonlocal s
        c = s.count(old)
        assert c and (expected is None or c == expected), (old, c, expected)
        s = s.replace(old, new)
        changes.append({'expression': old, 'replacement': new, 'count': c})

    rep('#include "binder.h"', '#include "binder.h"\n#include "d60_abi.h"', 1)
    rep('current->group_leader->pid', 'd60_pid(d60_leader(current))')
    rep('current->group_leader', 'd60_leader(current)')
    rep('current->pid', 'd60_pid(current)')
    rep('current->signal->rlim[RLIMIT_NICE].rlim_cur', 'd60_rlimit(current, RLIMIT_NICE)', 1)
    rep('task_rlimit(proc->tsk, RLIMIT_NOFILE)', 'd60_rlimit(proc->tsk, RLIMIT_NOFILE)', 1)
    rep('unlock_task_sighand(proc->tsk, &irqs)', 'd60_unlock_sighand(proc->tsk, &irqs)', 1)
    rep('proc->tsk->cred->euid', 'd60_euid(proc->tsk)', 1)
    rep('current->cred->euid', 'd60_euid(current)')
    rep('inode->i_private', 'd60_inode_private(inode)', 1)
    rep('kzalloc(', 'd60_kzalloc(')
    rep('alloc_page(GFP_KERNEL | __GFP_HIGHMEM | __GFP_ZERO)', 'd60_alloc_page()', 1)
    rep('map_vm_area(&tmp_area, PAGE_KERNEL,', 'map_vm_area(&tmp_area, d60_page_kernel(),', 1)
    rep('static int __init binder_init(void)', 'int d60_binder_init(void)', 1)
    rep('device_initcall(binder_init);', '/* Boot initcall redirected by offline image builder. */', 1)
    rep(
        'static char *binder_devices_param = CONFIG_ANDROID_BINDER_DEVICES;',
        'static char *binder_devices_param = "binder,hwbinder,vndbinder";',
        1,
    )
    start = s.index('int d60_binder_init(void)')
    prefix, init = s[:start], s[start:]
    needle = '\n\treturn ret;\n\nerr_init_binder_device_failed:'
    assert init.count(needle) == 1
    init = init.replace(
        needle,
        '\n\tpr_info("D60_BINDER_v6: registered binder,hwbinder,vndbinder with SG support\\n");' + needle,
        1,
    )
    (SRC / 'binder_d60.c').write_text(prefix + init, encoding='utf-8')
    (HERE / 'd60-binder-adaptations.json').write_text(json.dumps(changes, indent=2), encoding='utf-8')
    return SRC / 'binder_d60.c'


def compile_obj(source: Path, extra_inc=None) -> Path:
    dest = HERE / (source.stem + '.o')
    includes = [
        SRC,
        M8_REF / 'drivers' / 'staging' / 'android',
        M8_REF / 'arch/arm/include',
        M8_REF / 'arch/arm/include/generated',
        M8_REF / 'include',
        M8_REF / 'arch/arm/include/uapi',
        M8_REF / 'arch/arm/include/generated/uapi',
        M8_REF / 'include/uapi',
        M8_REF / 'include/generated/uapi',
        M8_REF / 'arch/arm/mach-mt6582/include',
        M8_REF / 'drivers/misc/mediatek/mach/mt6582/include',
    ]
    if extra_inc:
        includes = extra_inc + includes
    cmd = [
        sys.executable, '-m', 'ziglang', 'cc',
        '-target', 'arm-freestanding-eabi', '-mcpu=cortex_a7', '-marm',
        '-msoft-float', '-ffreestanding', '-fno-builtin', '-fno-common',
        '-fno-strict-aliasing', '-fno-pic', '-fno-stack-protector',
        '-fno-unwind-tables', '-fno-asynchronous-unwind-tables',
        '-nostdinc', '-D__KERNEL__', '-D__LINUX_ARM_ARCH__=7',
        '-DKBUILD_MODNAME="d60binder"',
        '-include', str(M8_REF / 'include/linux/kconfig.h'),
        '-Wno-unknown-warning-option', '-Wno-gnu-variable-sized-type-not-at-end',
        '-Wno-unused-value', '-Wno-pointer-sign',
        '-O2', '-c', str(source), '-o', str(dest),
    ]
    for inc in includes:
        cmd.extend(['-I', str(inc)])
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        print((p.stdout + p.stderr).decode('utf-8', errors='replace'))
        raise RuntimeError(f'Compile failed for {source}')
    return dest


def get_undef_syms(obj_path: Path) -> list:
    with obj_path.open('rb') as f:
        ef = ELFFile(f)
        symtab = ef.get_section_by_name('.symtab')
        return sorted({
            s.name for s in symtab.iter_symbols()
            if s.name and s['st_shndx'] == 'SHN_UNDEF'
        })


def link_payload(mode: str, obj_path: Path, entry_name: str, syms: dict):
    # Verified directly from D60 disassembly (omitted from kallsyms):
    extra_syms = {'system_freezing_cnt': 0xc0bd3dfc}
    discarded_only = {'param_ops_bool', 'param_ops_charp', 'param_ops_uint'}
    undefs = get_undef_syms(obj_path)
    imports = {}
    missing = []
    for name in undefs:
        if name in syms:
            imports[name] = syms[name]
        elif name in extra_syms:
            imports[name] = extra_syms[name]
        elif name in discarded_only:
            continue
        else:
            missing.append(name)
    assert not missing, f'Missing symbols in D60 kallsyms for {mode}: {missing}'

    ld_lines = [
        'OUTPUT_FORMAT(elf32-littlearm)',
        f'ENTRY({entry_name})',
    ]
    for name, addr in sorted(imports.items()):
        ld_lines.append(f'{name} = {hex(addr)};')
    ld_lines += [
        'SECTIONS {',
        f' . = {hex(APPEND_BASE)};',
        ' .text : { *(.text .text.* .init.text) }',
        ' .rodata : { *(.rodata .rodata.*) }',
        ' .data : { *(.data .data.*) }',
        ' .bss : { *(.bss .bss.* COMMON) }',
        ' /DISCARD/ : { *(.ARM.exidx* .ARM.extab* .comment .note* __param .initcall* .modinfo) }',
        '}',
    ]
    ld_path = HERE / f'{mode}-payload.ld'
    ld_path.write_text('\n'.join(ld_lines) + '\n', encoding='utf-8')
    elf_path = HERE / f'{mode}-payload.elf'
    cmd = [
        sys.executable, '-m', 'ziglang', 'ld.lld',
        '-T', str(ld_path), str(obj_path), '-o', str(elf_path),
    ]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        print((p.stdout + p.stderr).decode('utf-8', errors='replace'))
        raise RuntimeError(f'Link failed for {mode}')

    # Flatten ELF sections into binary blob starting at APPEND_BASE
    with elf_path.open('rb') as f:
        ef = ELFFile(f)
        symtab = ef.get_section_by_name('.symtab')
        entry = None
        remaining_undef = []
        for s in symtab.iter_symbols():
            if s.name == entry_name:
                entry = int(s['st_value'])
            if s.name and s['st_shndx'] == 'SHN_UNDEF':
                remaining_undef.append(s.name)
        assert entry is not None, f'Entry {entry_name} not found'
        # Verify no active section relocations remain; discarded __param may leave dead symtab entries.
        unexpected_undef = [u for u in remaining_undef if u not in discarded_only]
        assert not unexpected_undef, f'Unexpected undefs: {unexpected_undef}'
        for sec in ef.iter_sections():
            assert sec['sh_type'] not in ('SHT_REL', 'SHT_RELA'), f'Unexpected relocation section {sec.name}'

        sec_info = {}
        end_addr = APPEND_BASE
        for sname in ('.text', '.rodata', '.data', '.bss'):
            sec = ef.get_section_by_name(sname)
            if sec and sec['sh_size'] > 0:
                sa = int(sec['sh_addr'])
                ssz = int(sec['sh_size'])
                sec_info[sname] = {'address': hex(sa), 'bytes': ssz}
                end_addr = max(end_addr, sa + ssz)
        blob = bytearray(end_addr - APPEND_BASE)
        for sname in ('.text', '.rodata', '.data'):
            sec = ef.get_section_by_name(sname)
            if sec and sec['sh_size'] > 0:
                sa = int(sec['sh_addr'])
                data = sec.data()
                blob[sa - APPEND_BASE:sa - APPEND_BASE + len(data)] = data
        # .bss stays zero-filled inside blob

    bin_path = HERE / f'{mode}-payload.bin'
    bin_path.write_bytes(bytes(blob))
    assert len(blob) <= 0x30000, f'Payload too large: {len(blob)}'

    meta = {
        'mode': mode,
        'entry': entry,
        'entry_hex': hex(entry),
        'base': APPEND_BASE,
        'base_hex': hex(APPEND_BASE),
        'end': end_addr,
        'end_hex': hex(end_addr),
        'bytes': len(blob),
        'sha256': hashlib.sha256(bytes(blob)).hexdigest(),
        'sections': sec_info,
        'undefined': remaining_undef,
        'stock_imports': {k: hex(v) for k, v in sorted(imports.items())},
        'hardware_tested': False,
    }
    (HERE / f'{mode}-payload.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')
    print(f'[{mode}] base={hex(APPEND_BASE)} entry={hex(entry)} end={hex(end_addr)} bytes={len(blob)} imports={len(imports)} sha256={meta["sha256"][:16]}...')


def main():
    syms = load_kallsyms()
    probe_obj = compile_obj(SRC / 'probe_d60.c')
    link_payload('probe', probe_obj, 'd60_append_probe', syms)

    binder_src = adapt_binder_source()
    binder_obj = compile_obj(binder_src)
    link_payload('binder', binder_obj, 'd60_binder_init', syms)


if __name__ == '__main__':
    main()
