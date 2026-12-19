# 实例复盘：好记星 D60（MT6582 / Android 5.0.2 → 8.1.0）

本文记录本次方法论的完整验证实例——将一台出厂 Android 5.0.2（无内核源码、低性能 eMMC、定制扫描硬件）的词典笔升级为永久固化的 Android 8.1.0（LineageOS 15.1 `sprout` 底包）。

---

## 一、设备基线与前后对比

| 维度 | 升级前（原厂） | 升级后（永久固化） |
| --- | --- | --- |
| 设备型号 / SoC | 好记星 D60 / MT6582（ARM32 `armeabi-v7a`） | 同硬件 |
| 内核版本 | Linux `3.10.54`（闭源无源码） | Linux `3.10.54` + 二进制追加多域 SG Binder（`v6.2`） |
| Android 版本 | Android `5.0.2`（API 21，隐藏设置禁 ADB） | Android `8.1.0` / LineageOS `15.1`（API 27，保留独立 Root ADB） |
| `BOOTIMG` 大小 | `6.00 MiB`（分区上限） | `4,809,602 B`（填充为 `6,291,456 B`，余量 `1,481,854 B`） |
| `SYSTEM` (`mmcblk0p5`) | 原厂系统分区 | `3,616 MiB` ext4（`3.3G` 已用，含 Oreo + 3 个扫学核心应用 + 中英词库 + 原厂隔离库 + 种子） |
| `CACHE` (`mmcblk0p6`) | 原厂缓存分区 | `32 MiB` ext4（`^64bit,^metadata_csum`，存放 `d60_rescue_boot.img` 与启动日志） |
| `USRDATA` (`mmcblk0p7`) | `2.19 GiB` | **`3.63 GiB`（`3,714.5 MiB`，扩容 `+1,472 MiB`）** |
| 显示 / 方向 | `400×960`（默认左手握笔） | `400×960` BGRA，`D60RotationOverlay` 设为右手握笔（`ROTATION_270`） |
| 相机 | 扫描头 + 后置 | `gc02m1b`（`OpenID:0` 扫描 `128×128` + 补光灯）+ `gc5025`（`OpenID:1` 默认后置，预览 + `1.22 MB` JPEG 实拍） |
| 音频 | 正常 | 17 个原厂库 + `/data/nvram` 真实校准，消除底噪；录音 `RMS=263.22` |
| 桌面与开机动画 | 定制锁定桌面 / 原厂动画 | 原生 `Trebuchet` 桌面（Home 键可退出扫学）+ `384×128` 60fps LineageOS 15.1 动画 |

---

## 二、核心故障与精确修复总表

这是整个升级过程中最具复用价值的工程记录：

| # | 现象 / 报错 | 根因定位 | 精确修复方案 | 对应源码 |
| --- | --- | --- | --- | --- |
| 1 | 隐藏设置无法开 ADB | 出厂固件禁用调试入口 | 仅改 ramdisk 注入静态 `adbd`+`busybox` 制作解锁/救砖 `BOOTIMG` | `boot-and-partition/build_root_adb_boot.py` |
| 2 | Oreo 启动即卡死（缺 `hwbinder`/`vndbinder`/SG） | 原厂 3.10.54 Binder 仅单节点且无 SG 事务 | 无源码二进制尾部追加 `binder_d60.c` + 重定位 `initcall`，经 Unicorn 仿真与自动回退验证 | `kernel-patch-mt6582-3.10.54/` |
| 3 | 屏幕严重花屏 | 硬件 `private_handle_t` 行跨距 `stride=416` 而非 `400` | `fbdev_post.c` 从 `h[11]` 动态读取真实 `stride` 并走 ARM 字突发拷贝 | `userspace-shims/fbdev_post.c` |
| 4 | 拔掉 USB 后系统死机 | ADB 会话断开向框架进程发送 `SIGHUP` | `d60_daemonize.c` 双重 `fork`+`setsid` 让容器脱离至 `PPID=1` | `userspace-shims/d60_daemonize.c` |
| 5 | 蓝牙无法开启 / CONSYS panic | Linux 3.10 `/dev/stpbt` 无 `.aio_write`，`writev()` 被拆为 1 字节包；HCI `0x1004` 返回 `max_page=2` | `d60_bt_compat.c` 合并 `writev()` 为原子 `write()`，钳制 `max_page 2→1` | `userspace-shims/d60_bt_compat.c` |
| 6 | 播放音频时伴随明显底噪 | 缺失原厂 `/data/nvram/APCFG/APRDCL/` 音量校准，HAL 回落默认增益 | 从原厂备份 NVRAM 写入 `/system/d60/seed/nvram/`，`checkNvramReady` 检测返回 `1`（`fail=0`） | `userspace-shims/d60_stock_audio_compat.c` |
| 7 | `cameraserver` 启动即报 `don't trust clientUid 0` | `cameraserver` 在 root 下运行 | 使用 `/sbin/busybox chpst -u 1047:1006 /system/bin/cameraserver` 启动 | `boot-and-partition/scripts/d60_framework_boot.sh` |
| 8 | 相机 `tile_driver_init` 失败 | 原厂 `libdpframework.so`、`libcamdrv.so` 符号被外部库抢占 | 离线为其 ELF 动态段写入 `DT_SYMBOLIC` | `userspace-shims/patch_d60_cam_symbolic.py` |
| 9 | 相机内存分配/预览异常 | MTK `libcam.client.so` 在 `mRequestMemory` 丢弃 `arg4 (user)`；`StreamImgBuf` 直接按 `handle - 0x3c` 读 `ANativeWindowBuffer` | `d60_camera_compat.c` 用 4 槽跳板补齐 `user` cookie，并包装 `preview_stream_ops` 伪造 `ANativeWindowBuffer` | `userspace-shims/d60_camera_compat.c` |
| 10 | 首次永久冷启动 `system_server` exit 9 | Android `init` 默认 `umask 0077`，创建的 `/dev/d60-framework` 与 `/data/*` 为 `0700` | 在 `d60_bootstrap.sh` 与 `d60_framework_boot.sh` 顶部强制 `umask 0022` 并显式设权 | `boot-and-partition/scripts/d60_bootstrap.sh` |
| 11 | 扩容 `p7` 后打不开原生桌面、退不出扫学 | `org.lineageos.setupwizard` 在新 `USRDATA` 上劫持 `HOME` 并屏蔽 Home 键 | `firstboot` 写入 `device_provisioned=1`、`user_setup_complete=1`、禁用 `SetupWizard` 并锁定 `Trebuchet` 为默认桌面 | `boot-and-partition/scripts/d60_framework_boot.sh` |
| 12 | `Camera2` 报错「使用相机前请先插入 SD 卡」 | `/data/media/0` 归属 `root:root 0755`，阻塞了 UID `1023` 的 FUSE `sdcard` 守护进程 | `boot_completed=1` 后执行 `chown -R 1023:1023 /data/media/0` + `chmod 0775` 并创建 `DCIM/Camera` | `boot-and-partition/scripts/d60_framework_boot.sh` |
| 13 | 拍照快门后 `sCancelBuffer` `SIGSEGV`（`r0=0`） | `setPreviewWindow` 在调 `real_fn` **之前**清零了 `ctx->pool[j].real_ptr`，旧 `DisplayClient` 析构时传回了伪造指针 | 保留 `pool` 与 `owner_win` 直到 `real_fn` 返回后再清理，并拦截无效伪造指针 | `userspace-shims/d60_camera_compat.c` |
| 14 | 拍照编码完成（1.2 MB）但 `RequestThread-1` 超时 | 反汇编 `libcam.camadapter.so` 确认 MTK 用 `0x40000000`/`0x11` 发快门、用 `0x80000000` 发带 8 字节头的 JPEG，被 AOSP `CameraClient` 丢弃 | 在 `tramp_notify`/`tramp_data` 中翻译为 `CAMERA_MSG_SHUTTER (0x0002)` 与剥头重分配的 `CAMERA_MSG_COMPRESSED_IMAGE (0x0100)` | `userspace-shims/d60_camera_compat.c` |
| 15 | 扩容后 `e2fsck` 报 `resize_inode` 警告；`adb reboot` 卡死 | `e2fsprogs 1.43.3` `resize2fs` 残留 inode 7 警告；精简 ramdisk 无原厂 `init` | 跑 `e2fsck -f -y` + `e2fsck -f -n`（`rc=0`）；改用短超时 `busybox reboot -f` | `boot-and-partition/README.md` |
| 16 | 没有开机动画 / 原动画宽 `480px` 溢出 | 启动脚本未拉起 `/system/bin/bootanimation`，且 `surfaceflinger` 延后在 Wi-Fi 之后 | 用 `resize_bootanimation.py` 缩至 `384×128` `ZIP_STORED`；在 `d60_framework_boot.sh` 早期拉起显示栈与 `bootanimation` | `boot-and-partition/resize_bootanimation.py` |

---

## 三、最终验证关键指标

- **冷启动 `boot_id` 验证**：`boot_id` 切换后，`/mnt/system` 挂载为只读 `ro`，`sys.boot_completed=1`，`/data/media/0` 与 `/data/media/0/DCIM/Camera` 归属 `media_rw:media_rw (1023:1023) drwxrwxr-x`。
- **实拍验证日志**：
  - `D60CamCompat: translated MTK ext shutter -> CAMERA_MSG_SHUTTER (slot=0 e2=1)`
  - `D60CamCompat: translated MTK ext JPEG slot=0 ext_type=16 raw_sz=1221029 -> jpg_sz=1221021`
  - 人类实机确认：「可以正常拍照了」。
- **开机动画验证**：`bootanimation_d60_384x128.zip`（2,479,306 B，480 张 PNG，全 `ZIP_STORED`，`desc.txt` 为 `384 128 60`），人类确认全部搞定。
- **选择性裁剪**：移除 `Dialer`、`Email`、`Exchange2`、`messaging`、`Contacts`、`Eleven`、`AudioFX`（保留 `ContactsProvider`），丢弃古诗微课与冗余 OEM 软件。
