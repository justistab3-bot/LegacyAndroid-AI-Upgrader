# 零 `DT_NEEDED` Shim 编译命令与 15 条实战避坑铁律

对应代码目录：[userspace-shims/](../../../../userspace-shims/README.md) · [boot-and-partition/](../../../../boot-and-partition/README.md)。

## 零 `DT_NEEDED` Bionic32 `LD_PRELOAD` 标准编译命令

```python
from pathlib import Path
import subprocess, sys, ziglang

include = Path(ziglang.__path__[0]) / "lib/libc/include"
inc_flags = []
for d in ["arm-linux-musl", "generic-musl", "arm-linux-any", "any-linux-any"]:
    inc_flags += ["-isystem", str(include / d)]

subprocess.run([
    sys.executable, "-m", "ziglang", "cc",
    "-target", "arm-linux-musleabi", "-mcpu=cortex_a7",
    "-marm", "-O2", "-fno-builtin",
    "-shared", "-fPIC", "-nostdlib",
    "-Wl,--allow-shlib-undefined", "-Wl,-z,now",
    *inc_flags,
    "-o", "<out>.so", "<src>.c",
], check=True)
```

编译后强制检查：
- `readelf -d <out>.so` → **零 `NEEDED`**，`BIND_NOW` / `Flags: NOW`
- `readelf -h <out>.so` → `ELF32 ARM Version5 EABI, soft-float ABI (0x5000200)`
- `readelf -Ws --dyn-syms <out>.so | grep " UND "` → 仅限目标进程已有的 Bionic/dl 符号（无意外 `memcpy`/`memset`/`libc.so.6`）

## 15 条实战避坑铁律速查

| # | 陷阱 | 标准做法 |
| --- | --- | --- |
| 1 | `LD_PRELOAD` 带 `DT_NEEDED` 导致链接失败 | 严格按上方命令零 `DT_NEEDED` 编译并核验 `readelf` |
| 2 | Bionic32 `dlopen(..., 0x100)` 报错 | 32 位 Bionic 必传 `RTLD_NOW (2)`，禁止传 musl/glibc 的 `RTLD_GLOBAL (0x100)` |
| 3 | musl 64 位 `off_t` 调错 Bionic32 `mmap` | 显式声明 `extern void *m8_mmap(..., int32_t) __asm__("mmap");` |
| 4 | musl 与内核 `struct sigaction` 布局不符 | 手写 ARM32 内核 `k_sigaction` 并直调 syscall `174` |
| 5 | 原厂 HAL 污染全局 `/system/lib` | 用 `unshare -m` 仅为 `audioserver`、`camera.provider` bind-mount 原厂库 |
| 6 | 原厂相机 `.so` 内部符号被外部抢占 | 离线对冲突库（如 `libdpframework.so`、`libcamdrv.so`）加 `DT_SYMBOLIC` |
| 7 | `framework-res.apk` 重编失败/破坏签名 | 用静态 RRO Overlay（`isStatic="true"`），基于目标机 Oreo `framework-res.apk` 并对齐 `resources.arsc` |
| 8 | Linux 3.10 下 `nsenter -i/-u/-p` 报错 | 只传 `busybox nsenter -t $OWNER -m -- ...` |
| 9 | 精简 ramdisk 中 `adb reboot` 无限挂起 | 必用短超时 `/sbin/busybox sync; /sbin/busybox sleep 1; /sbin/busybox reboot -f` |
| 10 | Android 5 `adbd` ~4KB 行限与非 ASCII 路径报错 | 多行脚本推送 `/dev/*.sh` 再执行；`aapt2`/目录拉取避开中文路径 |
| 11 | Android 5 `adbd` 吞掉 `adb shell` 退出码 | 命令内显式 `echo RC=$?` 并核对 `sha256sum` |
| 12 | Oreo `/system/bin/pm|am|input` 无 `#!` | 用 `/system/bin/sh /system/bin/pm ...`（`am`/`input` 同理） |
| 13 | MTK `/dev/ebr1` 大块 `dd` 失败 | 读写 `/dev/ebr1` 必用 `bs=512 count=1024` |
| 14 | Oreo `mke2fs` 默认特性导致 Linux 3.10 拒挂 | 显式加 `-O ...,^64bit,^metadata_csum`；`resize2fs` 后必跑 `e2fsck -f -y` 与 `e2fsck -f -n` |
| 15 | 常见 Android 5→8 业务层暗雷 | ① 顶部 `umask 0022`；② `cameraserver` 用 `chpst -u 1047:1006`；③ `boot_completed=1` 后 `/data/media/0` `chown -R 1023:1023` + `chmod 0775`；④ MTK `/dev/stpbt` 合并 `writev()` + 钳制 `0x1004 max_page`；⑤ MTK 相机翻译 `0x40000000`/`0x80000000` 为 `0x0002`/`0x0100` 且 `setPreviewWindow` 在 `real_fn` 返回后再清缓冲池；⑥ `bootanimation.zip` 全 `ZIP_STORED` 且早期拉起 |
