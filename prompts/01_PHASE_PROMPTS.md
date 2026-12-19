# 分阶段 AI Agent 提示词模板（Phase 0 ~ Phase 7 + 交接 + 排错）

建议先用 [00_MASTER_PROMPT.md](./00_MASTER_PROMPT.md) 建立全局规则，再按本文件逐段复制推进。每段结束后务必先完成人工核对再粘贴下一段。

---

## Phase 0：解锁 Root ADB 与制作救砖镜像

```markdown
开始 Phase 0：
1. 只读解析我提供的原厂 `BOOTIMG.img`，输出 header（magic、kernel/ramdisk size、page size、MTK 512B header、cmdline 与分区上限）。
2. 参考 `boot-and-partition/build_root_adb_boot.py`，在不改动原厂内核二进制的前提下，向 ramdisk 注入静态 `adbd` 和 `busybox`，关闭 `ro.secure` / `ro.adb.secure`，生成 `RESCUE_BOOTIMG_ROOT_ADB.img`。
3. 校验输出镜像大小未超分区上限、可正确解包，并打印 SHA-256。
4. 完成后停下来，告诉我镜像路径和刷入方法，我刷入并确认 Root ADB 后再继续。
```

---

## Phase 1：实时基线采集、种子备份与可行性评估

```markdown
Root ADB 已连上，开始 Phase 1：
1. 采集并保存基线信息：`kallsyms.txt`、`dmesg.txt`、`getprop.txt`、`proc_snapshot.txt`、`packages.txt`、分区表与屏幕 `fb0` 参数（`xres`/`yres`/`bpp`/`line_length`）。
2. 一次性完整备份原厂校准与种子文件到本地工作区（绝对保留只读副本）：`/data/nvram/`、`BT_Addr`、音频/相机校准、`/system/etc/firmware/`、关键 OEM 授权 XML 与 `shared_prefs`。
3. 实测 eMMC 顺序读写速度（使用临时文件并在测后删除，不破坏原厂数据），顺便把 `RESCUE_BOOTIMG_ROOT_ADB.img` 备份到设备 `/cache/` 并核对 SHA-256。
4. 结合目标 Android 8.1 底包，输出一份硬件与驱动可行性矩阵（明确哪些需要二进制内核增补、哪些需要零 `DT_NEEDED` Shim、哪些需要子挂载命名空间隔离）。
5. 完成后停下来等我确认硬件清单和策略。
```

---

## Phase 2：无源码二进制内核增补（多域 SG Binder）

```markdown
进入 Phase 2（参考 `kernel-patch-mt6582-3.10.54/README.md`）：
1. 从本机 `BOOTIMG` 的 `zImage` 和实时 `kallsyms.txt` 解析压缩流边界、尾部表、`prefix_pointers`、PIC 字面量池引用及 `binder_initcall_slot`，生成本机专属 `decoder-layout.json`。
2. 用 Capstone 反汇编本机 `binder_open`/`binder_ioctl`/`binder_thread_write`/`binder_update_page_range`/`binder_init`，逐字段验证并生成本机专属 `abi.h`（绝不盲抄 D60 偏移）。
3. **Stage 1（Probe）**：编译最小 `probe.c`，生成追加镜像，先跑 Unicorn 解压仿真门禁（整段逐字节匹配），通过后带 `/cache` 自动回退机制刷入真机，验证探针执行日志与重启后 Root ADB 存活。
4. **Stage 2（Multi-Domain SG Binder）**：编译适配后的 `binder.c`（注册 `binder,hwbinder,vndbinder` + SG 支持），先通过解压仿真与 `binder_open` 仿真，再带自动回退刷入真机，实测 3 个节点的 `version`/`mmap`/`SG`/`close` 全部 `errno=0`，并验证 `sepolicy28` 加载成功。
5. 任何仿真失败或回退触发立即停止并汇报。完成后停下来汇报结果。
```

---

## Phase 3：无损 RAM 容器引导（显示 + 触摸 + 脱离 USB）

```markdown
Binder 与 sepolicy28 已实测通过，开始 Phase 3（保持原厂 SYSTEM/USRDATA 绝对只读，用 RAM 或临时挂载验证）：
1. 参考 `boot-and-partition/scripts/d60_framework_boot.sh` 和 `userspace-shims/` 编写并编译零 `DT_NEEDED` 的 `fbdev_post.so`、`property_guard.so`、`daemonize`（编译后必跑 `readelf -d`/`-Ws` 校验）。
2. 启动脚本强制第一行 `umask 0022`，用 `daemonize` 双重 `fork`+`setsid` 让容器脱离 ADB（`PPID=1`）。
3. `cameraserver` 从一开始就用 `chpst -u 1047:1006` 拉起。
4. 提前检查屏幕 `private_handle_t` 的真实 `stride`，修正任何花屏或像素错位，并验证触摸与背光。
5. 抓取 `screencap` 与 `fb0` 对比，完成后停下来让我人工确认屏幕和触摸是否正常。
```

---

## Phase 4：全硬件子系统对等测试（冻结闸门）

```markdown
屏幕与触摸已确认正常，开始 Phase 4（**在硬件全部确认前禁止移植厂商 APK**）：
请逐项打通并自动化自检以下子系统，缺符号先跑审计脚本再写最小化零 `DT_NEEDED` Shim：
1. Wi-Fi：`wmt_loader` + `6620_launcher` + `wpa_supplicant` 控制器 + `wificond` + 国内可达 `captive_portal_*_url`。
2. 蓝牙：验证 `/dev/stpbt` 是否需要合并 `writev()` 与钳制 `0x1004 max_page`（参考 `d60_bt_compat.c`），实测打开蓝牙且不 panic。
3. 音频（外放 + 麦克风）：子 `mount namespace` 隔离原厂音频 HAL，**直接注入 Phase 1 备份的原厂 `/data/nvram`** 以消除底噪，跑真实录音采样验证非零 RMS。
4. 摄像头（双摄预览 + 真实拍照 + 补光灯）：
   - 子 `mount namespace` 隔离原厂相机 HAL，检查是否需要 `DT_SYMBOLIC` 修补；
   - 补齐 compat Shim（`GraphicBuffer` / 原子操作 / `SensorManager` / `NvramDrv` / `setCallbacks` cookie 跳板 / `ANativeWindowBuffer` 封装）；
   - **必须端到端实测：打开后置相机 → 确认无“插入 SD 卡”提示 → 点击快门真实拍出有效 JPEG（检查 `FF D8 FF`..`FF D9`）→ 预览正常恢复 → 再连拍第二张不崩溃**；
   - 若 MTK HAL 走 `0x40000000`/`0x80000000` 扩展消息，参照 `d60_camera_compat.c` 翻译为 `0x0002` 与 `0x0100`，并确保 `setPreviewWindow` 在 `real_fn` 返回后再清理缓冲池。
   - 确认补光灯节点可正常开关。
5. 物理按键（`.kl`）、电池 `healthd`、TF 卡 `vold`、USB 拔线不死机、关机/重启监听（`sys.powerctl`）。

全部跑通后输出 `hardware_verification_report.json`，**立即停下来等我人工逐项物理核对签字**。
```

---

## Phase 5：厂商功能选择性移植与系统打磨

```markdown
本人已逐项物理确认硬件全部工作，开始 Phase 5：
1. 严格按我总控表中指定的保留/丢弃策略，选择性提取厂商核心 APK、必要依赖 `.so` 与词典/资源（丢弃不需要的模块和第三方 OEM 软件）。
2. 移除我指定不需要的原生系统 App，但**务必保留 `ContactsProvider` 等基础 ContentProvider**，以免影响系统稳定。
3. 通过静态 RRO Overlay 设定默认屏幕方向（不改 `framework-res.apk`；注意以目标机 Oreo 自身的 `framework-res.apk` 作基底并对齐 `resources.arsc`）。
4. 设定默认打开后置摄像头、首次启动禁用 `SetupWizard`（写 `device_provisioned=1`、`user_setup_complete=1`、设 `Trebuchet` 为默认 HOME，确保 Home 键可正常退出全屏应用）。
5. 配置幂等种子恢复（NVRAM、`BT_Addr`、授权/偏好 XML、`/data/media/0` 权限）。
6. 完成后停下来，等我人工测试所有核心业务功能、外放底噪、默认方向与按键返回桌面。
```

---

## Phase 6：永久固化、`EBR1` 扩容与开机动画

```markdown
全部功能已人工确认 OK，开始 Phase 6：
1. 将 Oreo 系统、隔离 HAL 库、零 `DT_NEEDED` Shims、RRO、种子（`/system/d60/seed/`）永久写入 `SYSTEM` 分区（确认有足够剩余空间）。
2. 参考 `boot-and-partition/build_d60_permanent_boot.py` 构建无自动回退的永久冷启动 `BOOTIMG.img`（`<= 分区上限`），保留 `/cache/d60-oreo/DISABLE` 急停开关与 `/cache/` 救砖镜像；确认 `d60_bootstrap.sh` 与 `d60_framework_boot.sh` 顶部都有 `umask 0022`。
3. （如需扩容 `USRDATA`）参考 `build_d60_ebr1.py`，先备份原厂 `EBR1`，缩小冗余分区并全额归入 `USRDATA`；MTK `/dev/ebr1` 读写必用 `bs=512 count=1024`，格式化 `CACHE`/`USRDATA` 给 Linux 3.10 必加 `^64bit,^metadata_csum`，`resize2fs` 后必跑 `e2fsck -f -y` 与 `e2fsck -f -n`（`rc=0`）。
4. （开机动画）使用 `boot-and-partition/resize_bootanimation.py` 将原版 `bootanimation.zip` 等比缩放到略小于物理屏宽（全 `ZIP_STORED`），并在 `d60_framework_boot.sh` 中**提前到 Wi-Fi 启动之前**拉起 `configstore`、`allocator`、`surfaceflinger` 和 `/system/bin/bootanimation`，在 `boot_completed=1` 后兜底置 `service.bootanim.exit=1`。
5. 写入并校验全部 SHA-256，使用短超时 `/sbin/busybox sync; /sbin/busybox sleep 1; /sbin/busybox reboot -f` 冷重启。
```

---

## Phase 7：冷启动全回归与发布封包

```markdown
开始 Phase 7（冷启动最终回归与封包）：
1. 核对新的 `boot_id`，确认 `/mnt/system` 挂载为 `ro`、`sys.boot_completed=1`、`service.bootanim.exit=1` 且 `bootanimation` 进程已干净退出。
2. 确认 `/data/media/0` 与 `DCIM/Camera` 为 `1023:1023 0775`，`cameraserver` 为 UID `1047`。
3. 回归验证：Wi-Fi/蓝牙存活、音频无底噪、后置相机连续实拍 2 张有效 JPEG 且无 `SIGSEGV`（验证后删掉测试照片）、扫描头切换与补光灯正常、Home 键可退出扫学回到原生桌面。
4. 在发布目录整理 `BOOTIMG.img`、`RESCUE_BOOTIMG_ROOT_ADB.img`、`EBR1.img`（如有）、`scatter.txt`、`SHA256SUMS.txt` 与 `BUILD_VALIDATION.json`，输出简洁的最终总结报告。
```

---

## 附 A：上下文交接提示词（窗口变长时使用）

```markdown
请写一份高密度、零推测的交接清单，包含：
1. 当前已永久完成并实机验证的事项（附精确文件路径、SHA-256、boot_id、分区表）。
2. 当前未完成/正在排查的唯一问题与已实证的日志/反汇编根因（严禁推测，未验证的明确标注“待验证”）。
3. 本机所有已踩过的坑与固定环境约束（ADB 路径、序列号、`nsenter` 参数、只读目录等）。
4. 下一个 Agent 接手后的精确第一步（先只读验证什么，再改什么）。
并在结尾给出一段可以直接粘贴给下一个 Agent 的开场提示词。
```

---

## 附 B：硬件故障定向排错提示词

```markdown
硬件出现异常：`<填写具体现象，如：拍照提示插入SD卡 / 快门后闪退 / 外放底噪 / 蓝牙打不开>`。
请严格按以下顺序排查，**不要凭经验盲改**：
1. 先收集实时进程状态、相关服务日志（`logcat`/重定向日志）、文件权限与 SELinux/namespace 视图。
2. 若涉及闭源 `.so` 崩溃或行为不符，用 `readelf`/`objdump`/Capstone 反汇编定位精确指令、参数与返回值，确认根因后再动代码。
3. 尽量把修复做成最小化、零 `DT_NEEDED` 的 Shim 或幂等脚本变更，避免破坏已验证通过的子系统。
4. 修复后必须冷重启或重跑完整端到端回归（含相关关联子系统回归），不要只验证局部就宣布修好。
```
