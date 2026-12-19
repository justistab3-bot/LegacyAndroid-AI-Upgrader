# 老设备（Android < 8.0）AI 驱动升级方法论

本方法论专为**没有内核源码、依赖闭源厂商 `.so` 与特化外设**的 Android 4.4 / 5.x / 6.x / 7.x 老设备设计，目标是通过 **AI Coding Agent 执行 + 人类物理闸门核对** 的协作模式，从 0 到 1 稳定升级至 **Android 8.1+（Project Treble 架构）**。

---

## 一、核心原则：为什么 AI + 人工闸门能跑通？

| 角色 | 擅长什么 | 严禁做什么 |
| --- | --- | --- |
| **AI Coding Agent** | 全量反汇编内核与 `.so`、ELF 缺失符号审计、零 `DT_NEEDED` C Shim 编写、Unicorn 仿真预检、日志精确定位、自动化脚本与 SHA-256 校验 | 未通过仿真门禁就刷写内核；凭猜测写未验证的偏移；擅自删除/改写原厂只读 Readback；绕过物理验证直接宣布成功 |
| **人类（设备持有者）** | 完成原厂全字库 Readback 备份与首次线刷、肉眼核对花屏/方向/补光灯/照片质量、物理操作按键/插拔 USB/TF 卡/麦克风录音/外放底噪、确定应用保留与裁剪策略 | 在未确认基线前覆盖原厂 `SYSTEM`/`USRDATA`；一次性塞给 Agent 模糊目标而不设阶段闸门 |

**两条最高安全公理**：
1. **Readback 绝对只读**：所有原厂回读镜像放到只读目录，一切改写只发生在副本与目标工作区。
2. **先无损、后永久**：所有新内核、新框架、新 Shim 必须先通过**救砖兜底（`/cache` 救砖镜像 + 自动回退）**或 **RAM/临时分区无损验证**，全部硬件由人类物理签字后，才允许写入 `SYSTEM`/`USRDATA` 并去掉回退逻辑。

---

## 二、优化后的 8 阶段标准路径（Phase 0 → Phase 7）

相比我们在 D60 首次摸索时走过的弯路，下面这条路径将所有高返工问题**前置到最早阶段**，预计可减少约 50% 的排错与重启次数。

```mermaid
flowchart LR
    P0["Phase 0<br/>只读备份与<br/>Root ADB 解锁"] --> P1["Phase 1<br/>实时基线采集与<br/>可行性矩阵"]
    P1 --> P2["Phase 2<br/>二进制内核增补<br/>(探针→Binder→仿真)"]
    P2 --> P3["Phase 3<br/>无损 RAM 容器<br/>显示与触摸点亮"]
    P3 --> P4["Phase 4<br/>全硬件对等测试<br/>(冻结&人工签字)"]
    P4 --> P5["Phase 5<br/>厂商功能选择性移植<br/>与系统打磨"]
    P5 --> P6["Phase 6<br/>永久固化 + EBR1扩容<br/>+ 开机动画"]
    P6 --> P7["Phase 7<br/>冷启动全回归<br/>与发布封包"]
```

### Phase 0：只读备份与 Root ADB 解锁
- **输入**：原厂线刷工具回读的全分区 Readback（至少包含 `BOOTIMG`、`EBR1`/`GPT`、`SYSTEM`、`NVRAM`、`PRO_INFO`）。
- **Agent 动作**：
  - 解析 `BOOTIMG` 格式、页大小、MTK 512 字节头、分区大小上限（如 6 MiB）。
  - 在不改动原厂内核的前提下，仅向 ramdisk 注入静态 `adbd` 与 `busybox`，生成 `RESCUE_BOOTIMG_ROOT_ADB.img`。
- **闸门**：人工刷入后，验证 `adb shell id` 返回 `uid=0(root)`，立即将该镜像备份到设备 `/cache/` 并记录 SHA-256。

### Phase 1：实时基线采集与硬件可行性矩阵
- **Agent 动作**（一次性采全，避免后续反复切回安卓 5）：
  - 导出 `kallsyms.txt`、`dmesg.txt`、`getprop.txt`、`proc_snapshot.txt`、`packages.txt`、屏幕参数（`xres`/`yres`/`bpp`/`stride`）与分区表。
  - **立即打包备份全部原厂校准与种子文件**：`/data/nvram/`、`BT_Addr`、音频/相机参数、OEM 授权 XML / `shared_prefs`、关键固件 `/system/etc/firmware/`。
  - **实测 eMMC 顺序读写速度**（判断是否有严重 I/O 瓶颈，避免把大包直接塞 `/system`）。
  - 若存在同硬件高版本兄弟机型（如 D60 Pro），仅将其用于对比/提取应用层 APK 与兼容线索，不盲刷其内核或驱动。
- **闸门**：输出硬件清单 + Android 8.1 兼容可行性矩阵，人工核对机身实际拥有的外设（是否有耳机孔、几颗补光灯、几个物理按键、有无 TF 卡槽）。

### Phase 2：无源码二进制内核增补（Multi-Domain SG Binder）
- **核心前提**：Linux 3.10 等旧内核缺乏 `/dev/hwbinder`、`/dev/vndbinder` 与 Scatter-Gather Binder 事务（`BC_TRANSACTION_SG`）。
- **Agent 动作**：
  1. 解析 `zImage` 压缩流起止、尾部元数据表、指针前缀与全部 PIC 字面量池引用。
  2. 反汇编原厂 `binder_open`/`binder_ioctl`/`binder_thread_write`/`binder_update_page_range`/`binder_init`，提取精确结构体偏移与页分配/映射常量写入 `abi.h`。
  3. **Stage 1（探针验证）**：先编最小 `probe.c` 追加到镜像尾部，重定向 `initcall`；必须先通过 **Unicorn 整段解压仿真**，再带自动回退机制刷机，确认探针在真实硬件上执行成功且 root ADB 正常。
  4. **Stage 2（多域 Binder）**：适配 `binder.c` 注册 `binder,hwbinder,vndbinder` 并启用 SG；通过解压仿真 + `binder_open` 仿真后带自动回退刷入，在真机验证 3 个节点 `version`/`mmap`/`SG (48/48)`/`close` 全部 `errno=0`，同时验证 `sepolicy28` 可写入 `/sys/fs/selinux/load`。
- **闸门**：3 个 Binder 节点与 `sepolicy28` 真机实测全 PASS。

### Phase 3：无损 RAM 容器引导（显示 + 触摸 + 脱离 USB）
- **Agent 动作**：
  - 将 Android 8.1 同架构底包（如 LineageOS 15.1 `sprout`）挂载到独立 `mount namespace`（原厂分区保持只读）。
  - **第一天就做对的 5 件事**（避免后续返工）：
    1. 启动脚本顶部强制 `umask 0022`。
    2. 使用双重 `fork` + `setsid`（`daemonize`）彻底脱离 ADB 会话（`PPID=1`）。
    3. `LD_PRELOAD` 中编译**零 `DT_NEEDED`** 的 `fbdev_post.so`（读取 `private_handle_t` 真实 `stride`，如 `416`）+ `property_guard.so`。
    4. `cameraserver` 从第一天起就以 `chpst -u 1047:1006` 启动。
    5. 不要在 `vold` 启动前过早 bind-mount `/data/media/0`，待 `sys.boot_completed=1` 后统一修权 `1023:1023 0775`。
- **闸门**：人工确认屏幕显示清晰无花屏、触摸坐标与背光调节正常。

### Phase 4：全硬件子系统对等测试（冻结闸门）
- **原则**：**硬件没有全部确认工作之前，绝不移植任何厂商 APK！**
- **逐项打通与实测**：
  - **Wi-Fi**：`wmt_loader` + `6620_launcher` + `wpa_supplicant` 控制守护 + `wificond` + 可访问的 `captive_portal_*_url`。
  - **蓝牙**：排查 `writev` 分包与 HCI 返回页钳制（`d60-bt-compat.so`），确认 `state=ON` 且可扫描。
  - **音频（外放 + 录音）**：在子 `mount namespace` 隔离原厂音频 HAL；**直接注入 Phase 1 备份的 `/data/nvram`**，消除未校准底噪；跑真实 `AudioRecord` 验证非零采样与 RMS。
  - **相机（预览 + 实拍 + 补光灯）**：
    - 在子 `mount namespace` 隔离原厂相机 HAL，先跑缺失符号审计脚本。
    - 按需为内部符号冲突库加 `DT_SYMBOLIC`（如 `libdpframework.so`、`libcamdrv.so`）。
    - 在 `compat.so` 中补齐 `GraphicBuffer`/原子操作/`SensorManager`/`NvramDrv` 快速失败/`setCallbacks` cookie 跳板/`ANativeWindowBuffer` 封装。
    - **必须验证完整拍照链路（`takePicture` → 真实 `IMG_*.jpg` 落盘 → 预览恢复 → 连续拍第二张不崩溃）**，不要只测预览！
    - 确认补光灯节点开关行为。
  - **物理按键 / 电池 / TF 卡 / 拔线 / 开关机**：适配 `.kl` 按键映射、`healthd`、TF 卡 `fstab`、`sys.powerctl` 重启/关机监听；人工做物理拔 USB 测试。
- **闸门**：生成硬件验证报告，**停下来等人类逐项物理核对并签字通过**。

### Phase 5：厂商功能选择性移植与系统打磨
- **Agent 动作**：
  - 按人类指定的“保留/丢弃”清单，仅提取核心功能 APK、必要依赖 `.so` 与词典资源（丢弃冗余微课、第三方 OEM 软件）。
  - 精简无用原生 App（如电话、短信、邮件、联系人、音乐、音效），**注意保留 `ContactsProvider` 等基础 ContentProvider** 避免系统报错。
  - 制作静态 RRO Overlay 调整默认屏幕方向（避免修改 `framework-res.apk`）。
  - 配置默认相机（如后置镜头 `pref_camera_id_key=1`）、禁用 `SetupWizard` 并锁定默认桌面（`Trebuchet`）。
  - 确保幂等种子注入（离线授权/偏好 XML/词典目录权限）。
- **闸门**：人工确认核心厂商功能、声音无底噪、屏幕方向与退出返回桌面全部符合预期。

### Phase 6：永久固化、分区扩容与开机动画
- **Agent 动作**：
  1. 将全部框架、兼容 Shim、隔离库、种子（`/system/d60/seed/`）写入 `SYSTEM` 分区（`mmcblk0p5`）。
  2. 制作无自动回退的永久 `BOOTIMG.img`（体积 `<= 分区上限`），保留 `/cache/d60-oreo/DISABLE` 急停救砖开关与 `/cache/` 救砖镜像。
  3. 如 `USRDATA` 空间紧张，备份 `EBR1` 后计算新分区边界（MTK `/dev/ebr1` 必须 `dd bs=512 count=1024`），按 `^64bit,^metadata_csum` 重建 `CACHE`/`USRDATA`，跑 `e2fsck -f -y` 与 `e2fsck -f -n` 确认 `rc=0`。
  4. **开机动画优化**：将原版 `bootanimation.zip` 等比缩放到略小于物理屏宽（如 `400px` 屏 → `384×128`），全量 `ZIP_STORED` 打包；在 `framework_boot.sh` 中**将 `configstore`/`allocator`/`surfaceflinger`/`bootanimation` 提前至 Wi-Fi 启动之前**，并在 `boot_completed=1` 后兜底置 `service.bootanim.exit=1`。
- **闸门**：执行 `busybox sync; busybox sleep 1; busybox reboot -f` 冷重启，验证完整冷启动进入桌面。

### Phase 7：冷启动全回归与开源/发布封包
- 验证新 `boot_id` 下：`/mnt/system` 为只读 `ro`、开机动画播完自动退出、`/data/media/0` 为 `1023:1023 0775`、双摄预览+连续拍照正常、音频无底噪、Wi-Fi/蓝牙/扫学正常、Home 键退出正常。
- 输出最终发布包（`BOOTIMG.img`、`RESCUE_BOOTIMG_ROOT_ADB.img`、`EBR1.img`、`scatter.txt`、`SHA256SUMS.txt`、`BUILD_VALIDATION.json`）。

---

## 三、优化路径 vs D60 首次实战路径

| 环节 | D60 首次实战走过的弯路 | 优化后的标准路径（直接省一半时间） |
| --- | --- | --- |
| 原厂 NVRAM 校准 | 等用户发现音频有底噪才回头找原厂 `/data/nvram` | Phase 1 一次性打包备份全量 `/data/nvram`、`BT_Addr` 与授权种子 |
| 相机测试范围 | Phase 4 只测了帧预览，固化后才发现 `takePicture` 缺 `0x40000000`/`0x80000000` 转换与 `sCancelBuffer` 崩溃 | Phase 4 必须实测「预览 → 拍照落盘 → 预览恢复 → 二次拍照」全闭环 |
| 相机进程 UID | 先以 UID 0 启动 `cameraserver` 触发权限校验崩溃再改 | 从第一天起就用 `chpst -u 1047:1006 /system/bin/cameraserver` |
| 冷启动权限与 `umask` | 永久启动首次被 `init` 的 `umask 0077` 坑死导致 `system_server` exit 9 | 启动脚本第一行固定写 `umask 0022` |
| `/data/media/0` 归属 | 过早 bind-mount 导致相机报「请插入 SD 卡」 | 在 `boot_completed=1` 后统一 `chown -R 1023:1023` 与 `chmod 0775` |
| SetupWizard 抢桌面 | 扩容清 `USRDATA` 后 `SetupWizard` 劫持 Home 键并困在扫学里 | `firstboot` 直接写入 `device_provisioned=1`、`user_setup_complete=1`、禁用 `SetupWizard`、设默认桌面 |
| 开机动画 | 放在 Wi-Fi 初始化后才起 `surfaceflinger`，且原包 `480×160` 溢出 `400px` 屏 | 早期拉起显示栈 + `bootanimation`，预先等比缩放到 `384×128` `ZIP_STORED` |

---

## 四、15 条实战避坑铁律（可直接喂给 AI Agent）

1. **Bionic32 `LD_PRELOAD` 必须零 `DT_NEEDED`**：用 `ziglang cc -target arm-linux-musleabi -mcpu=cortex_a7 -marm -O2 -fno-builtin -shared -fPIC -nostdlib -Wl,--allow-shlib-undefined -Wl,-z,now` 加 `musl` `-isystem` 头文件，编译后用 `readelf -d` / `-Ws` 严格核验。
2. **Bionic32 `dlopen` 禁止传 `0x100`**：那是 glibc/musl 的 `RTLD_GLOBAL`，在 32 位 Bionic 中非法，统一传 `RTLD_NOW (2)`。
3. **musl 头文件与 Bionic32 `mmap` 的 `off_t` 差异**：API 27 的 32 位 `mmap` 末参是 32 位 `int32_t`，需显式声明 `extern void *m8_mmap(..., int32_t) __asm__("mmap");`。
4. **musl 与内核 `rt_sigaction` 布局差异**：在 `LD_PRELOAD` 里抓 `SIGSEGV` 时要手写精确 ARM32 内核 `struct k_sigaction` 并直调 syscall `174`。
5. **用子 `mount namespace` 隔离旧版原厂 HAL**：`unshare -m` 只让 `audioserver` 和 `camera.provider@2.4-service` 看到原厂 `.so`，严禁污染全局 `/system/lib`。
6. **原厂 `.so` 内部符号冲突加 `DT_SYMBOLIC`**：若调用了预期存在的函数却崩溃或 `init` 失败，优先检查是否被 Oreo 同名符号抢占（如 `tile_driver_init`）。
7. **不要轻易修改 `framework-res.apk` 调方向**：用静态 RRO Overlay（`isStatic="true"`），以目标机 Oreo 自身的 `framework-res.apk` 作为 `-I` 基底，`resources.arsc` 必须未压缩并 4 字节对齐。
8. **Linux 3.10 仅支持 `sepolicy <= 28` 与 `mnt` 命名空间**：进入容器只用 `busybox nsenter -t $OWNER -m -- ...`，不要传 `-p`/`-u`/`-i`。
9. **精简 ramdisk 中禁止使用 `adb reboot`**：没有原厂 `init` 会无限挂起，改用带短超时的 `/sbin/busybox sync; /sbin/busybox sleep 1; /sbin/busybox reboot -f`。
10. **Android 5 `adbd` 单行命令限制与非 ASCII 路径坑**：多行脚本统一推送到 `/dev/*.sh` 再执行；`aapt2` 或 `adb pull` 目录遇到中文路径会报错，先放 ASCII 临时目录或 `tar` 后再拉。
11. **Android 5 `adbd` 不透传 `adb shell` 退出码**：关键步骤必须在命令里显式 `echo RC=$?` 并用 `sha256sum` 校验结果。
12. **Oreo `/system/bin/pm`、`/system/bin/am`、`/system/bin/input` 缺少 `#!`**：在 `nsenter` 中务必用 `/system/bin/sh /system/bin/pm ...` 调用。
13. **MTK `/dev/ebr1` 读写必须 `bs=512 count=1024`**：大块 `bs=65536` 在 `dumchar` 上会失败。
14. **给 Linux 3.10 格式化 ext4 必须加 `^64bit,^metadata_csum`**：否则新内核 `e2fsprogs` 默开的特性会导致老内核挂载失败；`resize2fs` 后必跑 `e2fsck -f -y` 和 `e2fsck -f -n`。
15. **MTK 旧版 HAL 私有消息与 `DisplayClient` 回收**：Android 5 MTK 相机通过 `0x40000000`（`EXT_NOTIFY`）发快门、`0x80000000`（`EXT_DATA`）发带 8 字节头的 JPEG；在 `setPreviewWindow` 包装层中**绝不能在 `real_fn` 返回前清空缓冲池指针**，否则析构旧 `DisplayClient` 时会向 Oreo `sCancelBuffer` 传入伪造指针引发 `SIGSEGV`。
