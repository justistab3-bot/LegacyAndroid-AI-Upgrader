---
name: legacy-android-upgrader
description: >-
  Guides an AI agent through upgrading closed-source pre-Android 8.0 devices (Android 4.4–7.1,
  including MT6582 / Linux 3.10.54 dictionary pens, learning tablets, and legacy handhelds) to
  Android 8.1+ (Project Treble) without kernel source using binary kernel augmentation,
  zero-DT_NEEDED userspace shims, and proactive human-in-the-loop interviews via the question
  tool. Activate when the user asks to upgrade an old Android device to Android 8+, backport
  multi-domain Binder without kernel source, port legacy vendor HALs to Treble, repartition
  MTK EBR1 storage, or customize boot animations and OEM feature migration.
---

# Legacy Android Upgrader (Android < 8.0 → 8.1+)

一套基于真实闭源设备升级（好记星 D60：MT6582 / Linux 3.10.54 / Android 5.0.2 → 8.1.0）提炼的可执行 Runbook。核心原则：**AI 负责二进制分析、代码增补、仿真门禁与日志归因；人类通过交互式问答工具（`ask_question` 或宿主等效工具）掌握功能取舍、硬件核对与方向决策。**

## 1. 安全红线（全程强制）

1. **Readback 绝对只读**：绝不修改、覆盖或删除原厂全字库 Readback 目录或参考工程目录中的任何文件。
2. **先备份、先仿真、再刷机**：写 `/dev/bootimg` 前必查 `/cache` 救砖镜像及 SHA-256；内核尾部追加必须先过 Unicorn 解压仿真与入口仿真，先刷 Probe 再刷完整多域 Binder，且带自动回退兜底。
3. **无损先行，永久置后**：全部真实硬件经人类物理核对并签字通过前，禁止改动原厂 `SYSTEM`/`USRDATA`/`EBR1`，也禁止提前移植 OEM 应用。
4. **零猜测**：内核 ABI 偏移、`.so` 缺失符号与崩溃原因必须通过反汇编/ELF 审计/实机日志实证；同一假设失败两次立即停下来用问题工具向人类汇报方向选择。
5. **禁测危险节点**：不盲目 `cat` 未知驱动 `/proc` 节点（如 MTK `/proc/driver/camsensor`），不随意向 `/dev/wmtWifi` 写 `0`。

## 2. 主动询问协议（强制使用问题工具）

在所有涉及**功能取舍、真实硬件范围、屏幕方向、默认应用、分区策略、排错路线**的关键节点，**严禁自行假设**，必须主动调用 `ask_question`（若宿主无此工具，则退化为带编号纯文本多选题）：

- 每次批量提问 **1–4 个**高度相关的问题，绝不把琐碎的是/否确认丢进 `ask_question`（简单 yes/no 直接用纯文本）。
- 推荐选项放第一位并加 `(Recommended)` 前缀。
- 不要手写选项编号或自行添加“Other/其他”项（UI 会自动添加）。
- 硬件清单、保留/移除 App、验收签字等集合选择必须设置 `is_multi_select: true`。
- 完整问答模板与分支动作见：[decision_interviews.md](./references/decision_interviews.md)。

## 3. 八阶段标准流程与 6 个交互闸门

### Phase 0：Readback 保护与 Root ADB 解锁 → **Gate A**
- 调用 `ask_question` 执行 **Gate A**（确认当前阶段、是否已有同平台高版本兄弟机固件、整体策略与只读目录）。
- 参考 [build_root_adb_boot.py](../../../boot-and-partition/build_root_adb_boot.py)，仅在 ramdisk 注入静态 `adbd` + `busybox` 生成 `RESCUE_BOOTIMG_ROOT_ADB.img`，校验大小与 SHA-256。
- 人工刷入并确认 `adb shell id` 为 `uid=0` 后，立即把该镜像备份到设备 `/cache/`。

### Phase 1：实时基线采集与种子备份 → **Gate B**
- 一次性采集 `kallsyms.txt`、`dmesg.txt`、`getprop.txt`、`proc_snapshot.txt`、`packages.txt`、分区表、`fb0` 参数、eMMC 顺序读写速度。
- 打包备份原厂 `/data/nvram/`、`BT_Addr`、`/system/etc/firmware/`、OEM 授权 XML 与 `shared_prefs`（后续消除音频底噪与恢复授权全靠它）。
- 调用 `ask_question` 执行 **Gate B**（多选确认真实物理外设清单，避免对不存在的耳机孔/补光灯/传感器做无用功）。

### Phase 2：无源码二进制内核增补（Multi-Domain SG Binder）
- 严格按照 [mt6582_binary_patch.md](./references/mt6582_binary_patch.md) 与 [kernel-patch-mt6582-3.10.54/](../../../kernel-patch-mt6582-3.10.54/README.md) 执行。
- 必须在本机重新解析 `zImage` 布局与反汇编 `binder_*` 函数生成专属 `abi.h`（绝不盲抄 D60 偏移）。
- **验证门禁**：Unicorn 解压仿真逐字节匹配 → Stage 1 Probe 真机通过 → Stage 2 Binder `binder_open` 仿真通过 → 真机 3 个节点（`binder`/`hwbinder`/`vndbinder`）`protocol=7`、`SG 48/48`、`errno=0` 及 `sepolicy28` 加载成功。

### Phase 3：无损 RAM 容器引导（显示 + 触摸 + 脱离 USB） → **Gate C**
- 使用零 `DT_NEEDED` 的 `fbdev_post.so`、`property_guard.so`、`daemonize` 拉起独立 `mount namespace` Oreo 8.1 容器（保持原厂分区只读）。
- 从第一天起遵守 [shims_and_pitfalls.md](./references/shims_and_pitfalls.md) 中的铁律：`umask 0022`、`cameraserver` 以 UID `1047:1006` 启动、`dlopen(..., 2)`、`stride` 从 `private_handle_t` 读取。
- 人工确认屏幕无花屏、触摸正常后，调用 `ask_question` 执行 **Gate C**（确认默认屏幕方向与握持习惯，决定是否制作静态 RRO 覆盖）。

### Phase 4：全硬件子系统对等测试 → **Gate D（硬阻断闸门）**
- 依次打通 Wi-Fi、蓝牙、音频（直接注入 Phase 1 原厂 `/data/nvram` + `AudioRecord` 采样验证）、双摄（预览 **+ 真实快门拍照落盘 `IMG_*.jpg` + 预览恢复 + 连拍第二张**）、补光灯、物理按键、电池、TF 卡、拔 USB 不死机与关机/重启监听。
- 遇到多种可行修复方案时，立即调用 `ask_question` 执行 **Gate X（排错方向选择）**。
- 全部自动检查通过后，调用 `ask_question` 执行 **Gate D**（多选请人类逐项物理核对）。**未获全项确认或人类豁免前，严禁进入 Phase 5！**

### Phase 5：厂商功能选择性移植与系统打磨 → **Gate E**
- 先调用 `ask_question` 执行 **Gate E**（OEM 核心功能保留/裁剪策略、原生冗余 App 多选卸载清单［务必保留 `ContactsProvider`］、默认启动相机镜头、默认桌面与 `SetupWizard` 处理）。
- 按用户选择提取 APK/依赖 `.so`/词典资源，配置静态方向 RRO、默认相机、禁用 `SetupWizard`、锁定默认桌面，并配置幂等种子恢复。

### Phase 6：永久固化、分区扩容与开机动画 → **Gate F**
- 先调用 `ask_question` 执行 **Gate F**（确认是否现在写入永久分区、是否执行 `EBR1` 扩容 `USRDATA`、开机动画策略）。
- 按 [boot-and-partition/](../../../boot-and-partition/README.md) 打包 `<= 分区上限` 的永久 `BOOTIMG.img`（保留 `/cache/*/DISABLE` 急停开关与救砖镜像）。
- 若需扩容：备份 `EBR1`，MTK `/dev/ebr1` 用 `dd bs=512 count=1024`，给 Linux 3.10 建 ext4 必加 `^64bit,^metadata_csum`，`resize2fs` 后必跑 `e2fsck -f -y` 与 `e2fsck -f -n`。
- 若加开机动画：用 [resize_bootanimation.py](../../../boot-and-partition/resize_bootanimation.py) 等比缩至略小于物理屏宽（全 `ZIP_STORED`），并在启动脚本早期拉起 `surfaceflinger` + `/system/bin/bootanimation`，`boot_completed=1` 后兜底置 `service.bootanim.exit=1`。

### Phase 7：冷启动全回归与发布封包
- 用短超时 `/sbin/busybox sync; /sbin/busybox sleep 1; /sbin/busybox reboot -f` 冷重启（禁止在精简 ramdisk 用 `adb reboot`）。
- 验证新 `boot_id` 下：`/mnt/system` 只读挂载、`bootanimation` 自动退出、`/data/media/0` 为 `1023:1023 0775`、双摄连拍 2 张有效 JPEG 无崩溃（测后清理）、音频无底噪、Wi-Fi/蓝牙/核心应用/Home 键正常。
- 输出 `BOOTIMG.img`、`RESCUE_BOOTIMG_ROOT_ADB.img`、`EBR1.img`（如有）、`scatter.txt`、`SHA256SUMS.txt`、`BUILD_VALIDATION.json`。

## 4. 按需查阅的参考文档

- 交互式问答模板（Gate A–F & Gate X）：[decision_interviews.md](./references/decision_interviews.md)
- MT6582 Linux 3.10.54 二进制内核增补清单：[mt6582_binary_patch.md](./references/mt6582_binary_patch.md)
- 零 `DT_NEEDED` Shim 编译命令与 15 条避坑铁律：[shims_and_pitfalls.md](./references/shims_and_pitfalls.md)
- 仓库完整实现：[kernel-patch-mt6582-3.10.54/](../../../kernel-patch-mt6582-3.10.54/README.md) · [userspace-shims/](../../../userspace-shims/README.md) · [boot-and-partition/](../../../boot-and-partition/README.md)
