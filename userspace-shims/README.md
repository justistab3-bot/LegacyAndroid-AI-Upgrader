# 零 `DT_NEEDED` Bionic32 用户态兼容性 Shim 手册

在 Android 8.1（Bionic API 27）容器中复用 Android 5.0（API 21）厂商闭源 `.so` 库，或者绕过缺失的 Oreo `init`/HIDL 能力时，直接链接外部库极易触发命名空间隔离错误或 `CANNOT LINK EXECUTABLE`。本目录提供了一套**零 `DT_NEEDED`（仅依赖进程已加载的符号或原生 ARM EABI `svc #0` 系统调用）**的 `LD_PRELOAD` 兼容层源码。

---

## 统一编译命令（`ziglang cc`）

先通过 Python 找到 `ziglang` 自带的 `musl` 头文件目录（仅在编译期提供 `<signal.h>`、`ucontext_t`、`stdint.h` 等声明，**运行期不链接 musl**）：

```python
from pathlib import Path
import subprocess, sys, ziglang

include = Path(ziglang.__path__[0]) / "lib/libc/include"
inc_flags = []
for d in ["arm-linux-musl", "generic-musl", "arm-linux-any", "any-linux-any"]:
    inc_flags += ["-isystem", str(include / d)]

cmd = [
    sys.executable, "-m", "ziglang", "cc",
    "-target", "arm-linux-musleabi",
    "-mcpu=cortex_a7",
    "-marm", "-O2", "-fno-builtin",
    "-shared", "-fPIC", "-nostdlib",
    "-Wl,--allow-shlib-undefined",
    "-Wl,-z,now",
    *inc_flags,
    "-o", "d60-camera-compat.so",
    "d60_camera_compat.c",
]
subprocess.run(cmd, check=True)
```

### 编译后强制门禁

```bash
# 1. 确认零 DT_NEEDED，且为 BIND_NOW / Flags: NOW
readelf -d <output>.so | grep -E "NEEDED|FLAGS|INIT_ARRAY"

# 2. 确认 ELF 头为 ELF32 ARM Version5 EABI, soft-float ABI (0x5000200)
readelf -h <output>.so | grep -E "Type:|Machine:|Flags:"

# 3. 确认 UND 导入仅包含 Bionic/dl 已存在的符号（无意外 memcpy/memset/libc.so.6）
readelf -Ws --dyn-syms <output>.so | grep " UND "
```

> [!WARNING]
> **Bionic32 `dlopen` 标志位陷阱**：`RTLD_GLOBAL` 在 glibc/musl 是 `0x100`，但在 Android 32-bit Bionic 中是非法标志！懒加载 `libui.so` 等库时必须传 `RTLD_NOW`（即 `2`），或直接传 `2`。

---

## 各模块作用与关键设计

| 文件 | 挂载目标进程 | 解决的问题与实现要点 |
| --- | --- | --- |
| `fbdev_post.c` + `fb_copy_arm.h` | `surfaceflinger` | 配合 0 字节 `hwcomposer.mt6582.so` 走 FB HAL 路径；从 `private_handle_t` (`h[11]`) 读取真实 `stride=416` 解决 `400×960` 花屏；使用 32 位 ARM 字突发拷贝加速 uncached fb0 写入；显式声明 32 位 `off_t` 的 `mmap`（避开 musl 头文件 64 位 `off_t` 差异）。 |
| `d60_property_guard.c` | 全局框架 | 将超过 Android 5 内核 31 字符限制的 Lineage 设置属性映射到短别名；SELinux 上下文切换时保留旧属性区；拦截 `ctl.{start,stop} wpa_supplicant` 转为 `sys.m8.wpa.request`；将 `sys.powerctl` 转发到 `sys.d60.powerctl` 避免关机/重启对话框卡死；锁定 `persist.mtk.wcn.combo.chipid=0x6582`。 |
| `d60_stock_audio_compat.c` | `audioserver`（子 mnt ns） | 将原厂 `__xlog_buf_printf` 桥接到 Android log（过滤低于 priority 4 避免 PCM 刷屏）；补齐 `android_atomic_inc`；通过 `svc #0` 实现 `_ZN7android15checkNvramReadyEv` 检测 `/data/nvram/APCFG/APRDCL/Audio_ver1_Vol_custom`（加载真实校准后彻底消除底噪）；stub 缺失的 MTK VoiceUnlock 与 ATV Binder 接口。 |
| `d60_bt_compat.c` | `bluetooth@1.0-service` | Linux 3.10 `/dev/stpbt` 只实现 `.write` 未实现 `.aio_write`，Oreo `H4Protocol::Send` 的 2-iovec `writev()` 会被拆成 1 字节包导致 CONSYS 固件 panic。本 Shim 将 ≤8 iovec 的 `writev()` 合并为单次原子 `write()`，并在 `read()` 中将 HCI `0x1004` 的 `max_page > 1` 钳制为 `1`（或将 `status 0x30` 改写为可用值）。 |
| `d60_camera_compat.c` | `camera.provider@2.4`（子 mnt ns） | 运行原厂 42 个相机库的完整兼容层：<br>1. 内核 ABI `rt_sigaction` 安装 `SIGSEGV` 符号打印器；<br>2. `__xlog_buf_printf` 与 7 个 `android_atomic_*` 补齐；<br>3. `GraphicBuffer` 构造与 `GraphicBufferMapper::lock/lockYCbCr`（`int` → `uint32_t` usage）懒转发至 Oreo `libui.so`；<br>4. `SensorManager` stub 与 `NvramDrv::readNvramData` 快速返回 `0x80000003`（避免每次 10 秒超时）；<br>5. `Cam1DeviceBase::setCallbacks` 4 槽跳板：补齐 `mRequestMemory` 丢失的 `user` cookie；**将 MTK `0x40000000`/`0x11` 快门通知翻译为 AOSP `CAMERA_MSG_SHUTTER (0x0002)`；将 MTK `0x80000000` 扩展 JPEG 数据剥离 8 字节头后重新 `get_mem` 分配 Oreo `camera_memory_t` 并翻译为 `CAMERA_MSG_COMPRESSED_IMAGE (0x0100)`**；<br>6. `Cam1DeviceBase::setPreviewWindow` 包装 `preview_stream_ops` 模拟 `ANativeWindowBuffer` (`handle - 0x3c`)：**在 `real_fn` 返回后再清理缓冲池并记录 `owner_win`，防止 `DisplayClient::cancelAllUnreturnBuffers` 把伪造指针传回 Oreo `CameraDevice::sCancelBuffer` 引发 `SIGSEGV`**。 |
| `d60_daemonize.c` | 框架启动器 | 双重 `fork` + `setsid` 将框架容器完全脱离 ADB 会话，使 `PPID=1`，解决拔掉 USB 线后 `SIGHUP` 杀进程或死机问题。 |
| `patch_d60_cam_symbolic.py` | 离线修补脚本 | 为原厂 `libdpframework.so` 和 `libcamdrv.so` 添加 `DT_SYMBOLIC` 标志，防止其内部符号（如 `tile_driver_init`）被 Oreo 同名或相邻库抢占。 |
| `audit_d60_camera.py` | 离线审计脚本 | 自动扫描原厂相机 `.so` 集合相对于 Oreo 系统库的缺失符号并导出 JSON（注意脚本顶部路径为 D60 参考路径，移植时需修改）。 |
| `d60_rotation_overlay/` | `/vendor/overlay/` | 静态 RRO 覆盖模板，配置默认横屏/右手握笔方向（无须改 `framework-res.apk`）。打包时注意用目标机自己的 `framework-res.apk` 作为 `-I` 基底，并对 `resources.arsc` 做 4 字节未压缩对齐与签名。 |

---

## 说明

- `d60_stock_audio_compat.c`、`d60_camera_compat.c` 中的路径 `/system/d60/stock-cam/libcam.device1.so` 与 `/data/nvram/...` 以及 `fbdev_post.c` 中的分辨率校验 `400×960` 为 D60 实例参数，移植到其他设备时请按实际分辨率与目录调整。
- 涉及 MTK 私有日志、`SensorManager` 或 `Camera1` 扩展的逻辑，移植非 MTK 芯片时可按“先审计缺失符号（`audit_d60_camera.py`），再按需最小化实现”的原则裁剪。
