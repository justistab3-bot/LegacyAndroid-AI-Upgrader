# 启动镜像、永久化固化、分区扩容与开机动画工具

本目录包含从“无损 RAM 调试”走到“完全永久化冷启动发布包”的全部核心构建脚本与运行期 Shell 编排脚本。

> [!NOTE]
> 脚本中的 `E:\好记星D60`、`E:\M8` 以及 `d60_framework_boot.sh` 中用于校验 D60 原厂偏好的示例 `pp39sdb4ghwlxf` 为参考实例常量。迁移至新设备时请先通读脚本并替换为目标机的路径、分区号、大小限制与 OEM 种子配置。

---

## 脚本说明

| 文件 | 用途 |
| --- | --- |
| `build_root_adb_boot.py` | **Phase 0**：从原厂只读 `BOOTIMG` 提取内核与 ramdisk，注入静态 `adbd` + `busybox`，生成解锁 Root ADB 的救砖启动镜像（`RESCUE_BOOTIMG_ROOT_ADB.img`，同时保留在 `/cache/d60_rescue_boot.img`）。 |
| `build_d60_permanent_boot.py` | **Phase 6**：将通过验证的多域 Binder 内核与精简 ramdisk（含 `/sbin/d60-bootstrap.sh`、独立 root `adbd`）打包为 `<= 6 MiB` 的永久冷启动 `BOOTIMG.img`，无自动回退，但保留 `/cache/d60-oreo/DISABLE` 急停救砖开关。 |
| `build_d60_ebr1.py` | **Phase 6**：基于原厂 `EBR1` 备份计算并生成安全的 MTK `EBR1.img`，缩小 `ANDROID`（`p5`）与 `CACHE`（`p6`）冗余空间并全额归入 `USRDATA`（`p7`）。D60 实测：`USRDATA 2.19 GiB → 3.63 GiB`（`+1,472 MiB`）。 |
| `resize_bootanimation.py` | **通用 CLI 工具**：将任意 `bootanimation.zip` 的所有 PNG 帧用 Pillow `LANCZOS` 等比缩放为目标尺寸（如 `384×128` 适配 `400×960` 竖屏），重写 `desc.txt` 并强制以 `ZIP_STORED`（未压缩）重新封装。 |
| `scripts/d60_bootstrap.sh` | 永久 ramdisk 入口：设置 `umask 0022`、检查 `/cache/d60-oreo/DISABLE`、挂载 `/mnt/system`（只读）、在临时命名空间对 `mmcblk0p7` 执行 `e2fsck -p`、校验 `.d60-oreo-volume` 标记后 `exec unshare -m` 拉起框架脚本。 |
| `scripts/d60_framework_boot.sh` | 核心编排脚本：准备挂载命名空间与 `/mnt` 共享传播、注入 `/system/d60/seed/` 原厂 NVRAM/BT_Addr、设置 Oreo/设备属性、**早期拉起 `configstore` + `allocator` + `surfaceflinger` + `/system/bin/bootanimation`**、隔离拉起音频/相机子命名空间（`cameraserver` 以 UID `1047:1006` 运行）、MTK WMT/Wi-Fi/BT 启动、关机/重启监听、首次启动禁 `SetupWizard` 与设默认桌面、等待 `boot_completed` 后修复 `/data/media/0` 权限为 `1023:1023 0775` 并兜底退出开机动画。 |
| `scripts/d60_stock_audio_service.sh` | `audioserver` 子命名空间隔离脚本：bind-mount 原厂 `audio.primary.mt6582.so` 与 `d60-stock-audio-compat.so`。 |
| `scripts/d60_camera_service.sh` | `camera.provider@2.4-service` 子命名空间隔离脚本：bind-mount 原厂 `camera.mt6582.so` 与 `d60-camera-compat.so`。 |
| `scripts/d60_wifi_service_controller.sh` | 轮询 `sys.m8.wpa.request` 管理 `wpa_supplicant` 启停（替代 Oreo `init`）。 |
| `scripts/d60_wificond_service.sh` | 守护拉起 `wificond` 并加载 `m8-wifi-scan-time.so`。 |

---

## 关键操作铁律

1. **MTK `/dev/ebr1` 读写块大小**：在 MTK `dumchar` 驱动上，`dd bs=65536` 可能失败，读写 `/dev/ebr1` 必须使用 `bs=512 count=1024`。
2. **Linux 3.10 的 `mke2fs` 特性标志**：在 Oreo（`e2fsprogs 1.43.3`）下格式化 `CACHE`/`USRDATA` 给 Linux 3.10 挂载时，**必须显式关闭 `64bit` 与 `metadata_csum`**：
   ```bash
   mke2fs -t ext4 -O has_journal,ext_attr,resize_inode,dir_index,filetype,extent,sparse_super,large_file,uninit_bg,^64bit,^metadata_csum /dev/block/mmcblk0p7
   ```
   若执行过 `resize2fs`，完成后必须再执行 `e2fsck -f -y` 并用 `e2fsck -f -n` 确认退出码为 `0`（修正 `resize_inode` `i_size` 警告）。
3. **Android `init` 默认 `umask 0077` 陷阱**：从 `init` 服务启动的 `d60-bootstrap.sh` 与 `d60-framework-boot.sh` 顶部必须写 `umask 0022`，否则创建的 `/dev/d60-framework` 和 `/data/*` 目录权限为 `0700 root:root`，导致 `system_server` 以 exit 9 崩溃。
4. **`/data/media/0` 权限陷阱**：`vold` 的 FUSE `sdcard` 守护进程运行在 UID `1023`（`media_rw`）。在 `vold` 挂载完成前过早 `mount --bind /data/media/0 /storage/emulated/0` 或把目录留成 `root:root`，会导致相机报错「使用相机前请先插入SD卡」。正确做法是在 `boot_completed=1` 后确保 `/data/media/0` 及子目录归属 `1023:1023`、权限 `0775`。
5. **精简 ramdisk 重启命令**：因不包含原厂 `init`，`adb reboot` 会无限挂起等待 `init` 响应。务必使用短超时的：
   ```bash
   /sbin/busybox sync; /sbin/busybox sleep 1; /sbin/busybox reboot -f
   ```
6. **`nsenter` 命名空间限制**：Linux 3.10 通常只启用 `mnt` namespace（`/proc/$OWNER/ns/mnt`），进入 Oreo 容器应使用 `/sbin/busybox nsenter -t $OWNER -m -- ...`，不要传 `-p`/`-u`/`-i`。
7. **`bootanimation.zip` 缩放用法**：
   ```bash
   python resize_bootanimation.py bootanimation_orig.zip bootanimation_d60.zip 384 128 60
   ```
   建议将宽高设为**小于物理屏宽（如 `400px` 屏选 `384px`）且等比**，防止边缘裁剪并确保全部条目均为 `ZIP_STORED`。
8. **紧急救砖开关**：若永久启动后框架异常但 ADB 仍存活，执行：
   ```bash
   touch /cache/d60-oreo/DISABLE && /sbin/busybox sync && /sbin/busybox reboot -f
   ```
   重启后将停留在纯 Root ADB 模式，方便排查或从 `/cache/d60_rescue_boot.img` 恢复基线。
