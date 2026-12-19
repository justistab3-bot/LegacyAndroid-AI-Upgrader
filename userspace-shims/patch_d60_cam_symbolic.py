"""Patch DT_FLAGS |= DF_SYMBOLIC (0x2) and insert DT_SYMBOLIC (16, 0) into working
copies of D60 stock libdpframework.so and libcamdrv.so so Oreo 8.1 Bionic resolves
each library's 23 colliding tile_* symbols locally first. Stock backups untouched."""
from pathlib import Path
import hashlib
import json
import struct
from elftools.elf.elffile import ELFFile

HERE = Path(__file__).resolve().parent
SRC_DIR = HERE / "stock_all_libs_tmp"
OUT_DIR = HERE / "patched_cam_libs"
OUT_DIR.mkdir(exist_ok=True)

DT_NULL = 0
DT_SYMBOLIC = 16
DT_FLAGS = 30
DF_SYMBOLIC = 0x2

results = {}
for name in ("libdpframework.so", "libcamdrv.so"):
    src = SRC_DIR / name
    data = bytearray(src.read_bytes())
    orig_len = len(data)
    with src.open("rb") as f:
        ef = ELFFile(f)
        dyn = ef.get_section_by_name(".dynamic")
        doff = dyn["sh_offset"]
        dsz = dyn["sh_size"]
        cap = dsz // 8

    # Find DT_FLAGS and first DT_NULL
    flags_idx = None
    null_indices = []
    has_symbolic = False
    for i in range(cap):
        tag, val = struct.unpack_from("<II", data, doff + i * 8)
        if tag == DT_FLAGS:
            flags_idx = i
        elif tag == DT_SYMBOLIC:
            has_symbolic = True
        elif tag == DT_NULL:
            null_indices.append(i)

    assert flags_idx is not None, f"{name}: DT_FLAGS not found"
    assert len(null_indices) >= 2, f"{name}: need >=2 DT_NULL slots, got {len(null_indices)}"

    old_tag, old_val = struct.unpack_from("<II", data, doff + flags_idx * 8)
    new_val = old_val | DF_SYMBOLIC
    struct.pack_into("<II", data, doff + flags_idx * 8, old_tag, new_val)

    if not has_symbolic:
        slot = null_indices[0]
        struct.pack_into("<II", data, doff + slot * 8, DT_SYMBOLIC, 0)

    assert len(data) == orig_len
    dst = OUT_DIR / name
    dst.write_bytes(data)

    # Re-parse with pyelftools to verify
    with dst.open("rb") as f:
        ef2 = ELFFile(f)
        dyn2 = ef2.get_section_by_name(".dynamic")
        tags2 = [(t.entry.d_tag, t.entry.d_val) for t in dyn2.iter_tags()]
        found_flags = [v for t, v in tags2 if t == "DT_FLAGS"]
        found_sym = [v for t, v in tags2 if t == "DT_SYMBOLIC"]
        found_null = [v for t, v in tags2 if t == "DT_NULL"]
        assert found_flags == [new_val], f"{name}: unexpected DT_FLAGS {found_flags}"
        assert found_sym == [0], f"{name}: DT_SYMBOLIC missing {found_sym}"
        assert len(found_null) >= 1, f"{name}: DT_NULL terminator missing"

    results[name] = {
        "src_sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
        "dst": str(dst),
        "dst_sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "old_dt_flags": hex(old_val),
        "new_dt_flags": hex(new_val),
        "dt_symbolic_added": not has_symbolic,
    }

(OUT_DIR / "patch_manifest.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
print(json.dumps(results, indent=2))
