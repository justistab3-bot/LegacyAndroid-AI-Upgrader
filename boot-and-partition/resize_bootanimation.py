#!/usr/bin/env python3
"""Resize an Android bootanimation.zip to target WxH while preserving ZIP_STORED.

Usage:
    python resize_bootanimation.py <in.zip> <out.zip> <width> <height> [fps]

Notes:
    - Android's native /system/bin/bootanimation requires uncompressed (ZIP_STORED)
      entries inside bootanimation.zip.
    - Palette-mode ('P') PNGs are converted to RGBA before Lanczos resampling so
      anti-aliased edges stay clean.
"""
from __future__ import annotations

import io
import struct
import sys
import zipfile
from pathlib import Path

from PIL import Image


def resize_bootanimation(
    src_zip: Path,
    dst_zip: Path,
    width: int,
    height: int,
    fps_override: int | None = None,
) -> tuple[int, str]:
    png_count = 0
    new_desc = ""

    with zipfile.ZipFile(src_zip, "r") as zin, zipfile.ZipFile(
        dst_zip, "w", compression=zipfile.ZIP_STORED
    ) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            zinfo = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zinfo.compress_type = zipfile.ZIP_STORED
            zinfo.external_attr = info.external_attr

            if info.filename == "desc.txt":
                lines = data.decode("utf-8").replace("\r\n", "\n").splitlines()
                header_parts = lines[0].split()
                if len(header_parts) < 3:
                    raise ValueError(f"Unexpected desc.txt header: {lines[0]!r}")
                fps = fps_override if fps_override is not None else int(header_parts[2])
                lines[0] = f"{width} {height} {fps}"
                new_desc = "\n".join(lines) + "\n"
                zout.writestr(zinfo, new_desc.encode("utf-8"))
            elif info.filename.lower().endswith(".png"):
                img = Image.open(io.BytesIO(data))
                if img.mode == "P":
                    img = img.convert("RGBA")
                resized = img.resize((width, height), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                resized.save(buf, format="PNG", optimize=False)
                zout.writestr(zinfo, buf.getvalue())
                png_count += 1
            else:
                zout.writestr(zinfo, data)

    # Structural verification
    with zipfile.ZipFile(dst_zip, "r") as zf:
        bad = [i.filename for i in zf.infolist() if i.compress_type != zipfile.ZIP_STORED]
        if bad:
            raise RuntimeError(f"Non-STORED entries detected: {bad}")
        pngs = sorted(n for n in zf.namelist() if n.lower().endswith(".png"))
        for sample in {pngs[0], pngs[len(pngs) // 2], pngs[-1]} if pngs else ():
            raw = zf.read(sample)
            w, h = struct.unpack(">II", raw[16:24])
            if (w, h) != (width, height):
                raise RuntimeError(f"{sample}: got {w}x{h}, expected {width}x{height}")

    return png_count, new_desc


def main(argv: list[str]) -> int:
    if len(argv) not in (5, 6):
        print(__doc__.strip())
        return 2
    src = Path(argv[1])
    dst = Path(argv[2])
    width = int(argv[3])
    height = int(argv[4])
    fps = int(argv[5]) if len(argv) == 6 else None
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive integers")
    count, desc = resize_bootanimation(src, dst, width, height, fps)
    print(f"OK: {dst} ({dst.stat().st_size} bytes, {count} PNGs, all ZIP_STORED)")
    print("desc.txt:\n" + desc.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
