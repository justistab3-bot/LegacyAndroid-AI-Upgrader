"""Build resized EBR1.img for D60: ANDROID 3616 MiB, CACHE 32 MiB, USRDATA 3714.5 MiB."""
from pathlib import Path
import hashlib
import struct
import sys

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

STOCK_EBR1 = Path(r'E:\好记星D60\GeekFlashTool_Readback_20261218215447921\EBR1.img')
LIVE_EBR1 = Path(r'E:\好记星D60\work\permanent\ebr1_stock_live.img')
OUT_EBR1 = Path(r'E:\好记星D60\out\D60_Oreo_8.1_Final\EBR1.img')

EBR1_BASE = 1024
MMC_TOTAL = 15203328

# Target partition layout (all relative to EBR1_BASE = 1024)
P5_LBA, P5_CNT = 123904, 7405568        # abs 124928, 3616.00 MiB (925,696 4K blocks)
P6_LBA, P6_CNT = 7529472, 65536         # abs 7530496, 32.00 MiB (8,192 4K blocks)
P7_LBA, P7_CNT = 7595008, 4287372287    # abs 7596032, 0xFFFFFFFF - 7595008 -> clipped to 7,607,296 (3714.50 MiB)


def dump_table(label: str, data: bytes):
    print(f'=== {label} (sig={data[510:512].hex()}) ===')
    for i in range(4):
        off = 446 + i * 16
        boot, sh, ss, sc, ptype, eh, es, ec, lba, cnt = struct.unpack_from('<BBBBBBBBII', data, off)
        if ptype or lba or cnt:
            abs_lba = EBR1_BASE + lba
            eff_cnt = min(cnt, MMC_TOTAL - abs_lba)
            print(f'  slot {i}: type=0x{ptype:02x} rel_lba={lba} abs_lba={abs_lba} '
                  f'raw_cnt={cnt} eff_cnt={eff_cnt} ({eff_cnt * 512 / 1048576:.2f} MiB)')


def main():
    stock = STOCK_EBR1.read_bytes()
    assert len(stock) == 524288, len(stock)
    assert stock[510:512] == b'\x55\xaa'
    if LIVE_EBR1.is_file():
        live = LIVE_EBR1.read_bytes()
        assert len(live) == 524288, len(live)
        assert live[:512] == stock[:512], 'Live /dev/ebr1 MBR sector differs from stock readback!'
        print('Verified live /dev/ebr1[:512] matches stock EBR1.img byte-for-byte.')

    dump_table('STOCK EBR1', stock[:512])

    # Mathematical invariants
    assert EBR1_BASE + P5_LBA + P5_CNT == EBR1_BASE + P6_LBA
    assert EBR1_BASE + P6_LBA + P6_CNT == EBR1_BASE + P7_LBA
    assert P7_LBA + P7_CNT == 0xFFFFFFFF
    assert MMC_TOTAL - (EBR1_BASE + P7_LBA) == 7607296
    assert P5_CNT % 8 == 0 and P6_CNT % 8 == 0  # 4K block aligned
    assert P5_CNT // 8 == 925696
    assert P5_CNT // 8 > 903197  # safe margin above resize2fs -P minimum

    # Modify ONLY the 3 logical partition entries in bytes 446..493
    new_ebr1 = bytearray(stock)
    for slot, (lba, cnt) in enumerate(((P5_LBA, P5_CNT), (P6_LBA, P6_CNT), (P7_LBA, P7_CNT))):
        off = 446 + slot * 16
        struct.pack_into('<BBBBBBBBII', new_ebr1, off, 0, 0, 0, 0, 0x83, 0, 0, 0, lba, cnt)

    assert len(new_ebr1) == 524288
    assert new_ebr1[510:512] == b'\x55\xaa'
    assert new_ebr1[:446] == stock[:446]
    assert new_ebr1[494:] == stock[494:]

    OUT_EBR1.write_bytes(bytes(new_ebr1))
    dump_table('NEW EBR1', bytes(new_ebr1[:512]))
    sha = hashlib.sha256(new_ebr1).hexdigest()
    print(f'Wrote {OUT_EBR1} ({len(new_ebr1):,} B, sha256={sha})')


if __name__ == '__main__':
    main()
