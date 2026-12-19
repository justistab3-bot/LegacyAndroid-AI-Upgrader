# LegacyAndroid-AI-Upgrader

一套**面向 AI Coding Agent 的老旧安卓设备（Android < 8.0，无内核源码）升级方法论与 MT6582 Linux 3.10.54 二进制内核增补工具集**。

本项目源于一次真实且完全跑通的闭源硬件升级实战：**好记星 D60 词典笔（联发科 MT6582 / ARM32 / Linux 3.10.54 / 出厂 Android 5.0.2）→ 永久固化 Android 8.1.0（LineageOS 15.1 `sprout` 底包）**，保留中英文全链路扫描识别、离线词典与 TTS，实现全硬件可用、扩容 `USRDATA`（2.19 GiB → 3.63 GiB）以及适配 `400×960` 竖屏的 60 fps 开机动画。

本仓库**不包含任何原厂固件镜像、专有 `.so` 动态库、OEM APK、词典资源、NVRAM 校准或个人密钥**；仅提供可公开复用的**方法论、AI 提示词模板、二进制内核增补工具、零 `DT_NEEDED` 用户态 Shim 源码与启动/分区脚本**。

---

## 核心思路

传统“刷 ROM”路径要求有内核源码、完整 Device Tree 与适配的 Android 8+ HAL。但大量 Android 4.4 / 5.x / 6.x 老设备只有闭源厂商 `BOOTIMG` 和旧版 `.so` 库。本方案借助 **AI Agent 在反汇编、ELF 符号审计、freestanding C 编写、仿真门禁与日志归因上的效率优势**，加上**人工物理核对闸门**，走出一条低砖险、可复现的升级路径：

```mermaid
flowchart TD
    A["原厂闭源 MT6582 Linux 3.10.54 内核<br/>(仅有 /dev/binder, 缺 hwbinder/vndbinder/SG)"] --> B["二进制尾部追加增补 (zImage append)<br/>重定位 binder_d60.c + 重定向 initcall 槽位"]
    B --> C["多域 Binder 内核<br/>(/dev/binder, /dev/hwbinder, /dev/vndbinder + SG)"]
    C --> D["精简 Ramdisk (/sbin/d60-bootstrap.sh)<br/>独立 root adbd + /cache/d60-oreo/DISABLE 救砖开关"]
    D --> E["Mount Namespace Oreo 8.1 容器<br/>(/mnt/system -> /system, mmcblk0p7 -> /data)"]
    E --> F["零 DT_NEEDED LD_PRELOAD Shims<br/>(fbdev_post / property_guard / bt_compat / daemonize)"]
    E --> G["子 Mount Namespace 隔离原厂 HAL"]
    G --> G1["audioserver<br/>(17 个原厂音频库 + NVRAM 校准)"]
    G --> G2["camera.provider@2.4<br/>(42 个原厂相机库 + DT_SYMBOLIC + MTK JPEG 转换)"]
    E --> H["早期拉起 SurfaceFlinger + bootanimation<br/>(384x128 ZIP_STORED, 启动完成自动退出)"]
```

---

## 仓库目录

| 路径 | 内容 |
| --- | --- |
| [METHODOLOGY.md](./METHODOLOGY.md) | 面向 AI 践行的老设备（< Android 8.0）升级完整方法论、优化后最优路径（Phase 0–7）与 15 条实战避坑铁律 |
| [CASE_STUDY_D60.md](./CASE_STUDY_D60.md) | 好记星 D60（MT6582 / 3.10.54 / Android 5.0.2 → 8.1.0）全过程实例复盘、指标对比与故障修复总表 |
| [prompts/00_MASTER_PROMPT.md](./prompts/00_MASTER_PROMPT.md) | 人类发给 AI Agent 的总控提示词（含设备信息表、安全红线、阶段闸门、人工核对协议） |
| [prompts/01_PHASE_PROMPTS.md](./prompts/01_PHASE_PROMPTS.md) | Phase 0 ~ Phase 7 分阶段接力提示词、上下文交接模板与硬件故障排错模板 |
| [.agents/skills/legacy-android-upgrader/](./.agents/skills/legacy-android-upgrader/SKILL.md) | **Agent Skill**：自动按 8 阶段推进，并在 6 个关键决策闸门（Gate A–F）主动调用 `ask_question` 向人类询问功能、方向与物理核对 |
| [kernel-patch-mt6582-3.10.54/](./kernel-patch-mt6582-3.10.54/README.md) | **核心**：MT6582 Linux 3.10.54 无源码二进制内核增补（尾部追加、PIC 重定位、ABI 抽取、Unicorn 仿真门禁、自动回退刷入） |
| [userspace-shims/](./userspace-shims/README.md) | 零 `DT_NEEDED` Bionic32 `LD_PRELOAD` 兼容层源码、`DT_SYMBOLIC` 补丁脚本与旋转 RRO 模板 |
| [boot-and-partition/](./boot-and-partition/README.md) | Root ADB 解锁、永久化 `BOOTIMG` 打包、`EBR1` 无损扩容、`bootanimation.zip` 缩放脚本与完整启动脚本参考 |
| [LICENSE](./LICENSE) | 双许可声明：自研文档/脚本/用户态 Shim 为 MIT；内核 Binder 增补派生自 Linux 3.10 为 GPL-2.0-only |

---

## 快速开始（人类 + AI Agent 协作）

1. **备份只读全字库 Readback**：先用 `GeekFlashTool` / `SP Flash Tool` 等工具回读原厂全分区（尤其 `BOOTIMG`、`EBR1`、`SYSTEM`、`NVRAM`、`PRO_INFO`），放到只读目录中，严禁 AI 修改。
2. **准备宿主机工具**：Python 3、`ziglang`（`pip install ziglang`，内置交叉编译器）、`pyelftools`、`unicorn`（内核仿真门禁）、`Pillow`（开机动画缩放）、`adb` 与目标机可引导的 Android 8.1 同架构底包（如 ARM32 `sprout` LineageOS 15.1）。
3. **填写设备表并发给 Agent**：复制 [prompts/00_MASTER_PROMPT.md](./prompts/00_MASTER_PROMPT.md)，填好目标机的 SoC、架构、内核版本、分区大小、Readback 路径、ADB 路径与硬件外设清单。
4. **按 Phase 0 → Phase 7 推进**：在 [prompts/01_PHASE_PROMPTS.md](./prompts/01_PHASE_PROMPTS.md) 中逐段发指令。**每个硬件验证节点都必须人工物理核对通过后才进入下一阶段**。
5. **参考实现路径提示**：`kernel-patch-mt6582-3.10.54/`、`userspace-shims/`、`boot-and-partition/` 保留了 D60 验证通过的原始脚本，其中包含 `E:\好记星D60`、`E:\M8` 及示例序列号/OEM 检查串等参考常量，复用至新设备时请先按各子目录 `README.md` 替换配置。

---

## 作为 Agent Skill 使用（支持主动弹窗询问人类）

仓库内置了标准 Skill：[`.agents/skills/legacy-android-upgrader/SKILL.md`](./.agents/skills/legacy-android-upgrader/SKILL.md)，可直接在 Antigravity 及兼容 `.agents/skills/` 发现机制的 AI Agent 中按需触发：

- **工作区自动发现**：把本仓库克隆到你的移植工作区后，Agent 会自动发现 `legacy-android-upgrader` 技能。
- **全局安装（可选，任选其一）**：
  ```bash
  # Antigravity 全局配置目录
  cp -r .agents/skills/legacy-android-upgrader ~/.gemini/config/skills/
  # 通用 .agents 目录（部分其他 Agent）
  cp -r .agents/skills/legacy-android-upgrader ~/.agents/skills/
  ```
- **主动提问机制（6 个硬闸门 + 排错闸门）**：Agent 不再自行猜测产品或硬件取舍，而是在关键节点主动调用 `ask_question`（无此工具时退化为编号多选题）向你确认：
  - **Gate A**（现状与升级策略）· **Gate B**（真实物理外设多选）· **Gate C**（屏幕方向与握持习惯）
  - **Gate D**（全硬件物理核对签字，硬阻断）· **Gate E**（OEM 裁剪、原生冗余 App 多选、默认镜头与桌面）· **Gate F**（永久固化、`EBR1` 扩容与开机动画）· **Gate X**（排错路线分叉）。

---

## 实例验证矩阵：好记星 D60（MT6582 / 3.10.54）

| 子系统 | 状态 | 实测摘要 |
| --- | --- | --- |
| 内核多域 Binder | ✅ PASS | `/dev/binder`、`/dev/hwbinder`、`/dev/vndbinder` 均支持 protocol 7 与 scatter-gather (`48/48`) |
| SELinux Policy | ✅ PASS | Linux 3.10 内核加载 `sepolicy28`（283,747 B，`permissive`） |
| 显示与触摸 | ✅ PASS | `400×960` BGRA，`fbdev_post` 修正 `stride=416`，与 `screencap` 383,900/384,000（99.97%）一致；`mtk-tpd` 触摸与背光正常 |
| 屏幕方向 | ✅ PASS | `D60RotationOverlay.apk` 将默认方向设为右手握笔（`mLandscapeRotation=3` / `ROTATION_270`） |
| Wi-Fi | ✅ PASS | `wmt_loader` + `6620_launcher` + `wlan0/p2p0` + `wpa_supplicant` + `wificond` 正常搜网联网 |
| 蓝牙 | ✅ PASS | `d60-bt-compat.so` 合并 `writev()` 并钳制 `0x1004 max_page 2→1`，`state=ON` |
| 音频外放 / 录音 | ✅ PASS | 17 个原厂库隔离运行；注入原厂 `/data/nvram` 后消除底噪（`checkNvramReady fail=0`）；16 kHz 录音 `RMS=263.22` |
| 双摄（预览 + 拍照） | ✅ PASS | `gc02m1b`（`OpenID:0` 扫描头）与 `gc5025`（`OpenID:1` 后置默认）均通过 `DT_SYMBOLIC` 与 `d60-camera-compat.so` 修复；实拍输出 `1.22 MB` JPEG（`0x40000000`/`0x80000000` 转换 + `sCancelBuffer` 池修复） |
| 补光灯 / 按键 / TF / 电池 | ✅ PASS | 扫描补光灯 `Flashlight_Ctl 1→0`、4 键 `mtk-kpd.kl`、TF 卡 `vold`、USB 拔线不死机、关机/重启链路、电池 `healthd` 正常 |
| 厂商选择性移植 | ✅ PASS | 仅保留中英文扫描识别、离线词典与 TTS；移除 7 个无用原生 App（保留 `ContactsProvider`）；原生 `Trebuchet` 桌面与 Home 键退出正常 |
| 永久固化与扩容 | ✅ PASS | 永久 `BOOTIMG` `4.59 MiB / 6.00 MiB`；`EBR1` 重分区将 `USRDATA` 从 `2.19 GiB` 扩至 `3.63 GiB`（`+1,472 MiB`） |
| 开机动画 | ✅ PASS | 原生 LineageOS 15.1 `bootanimation` 缩放至 `384×128` `ZIP_STORED`，早期启动并随 `boot_completed` 自动退出 |

---

## 开源许可与免责声明

- 本仓库采用**双许可**：原创文档、提示词模板、Python 工具、用户态 C Shims 与 Shell 启动脚本以 **MIT License** 开源；`kernel-patch-mt6582-3.10.54/src/binder_d60.c` 派生自 Linux 3.10 Binder 源码，遵循 **GPL-2.0-only**。详情见 [LICENSE](./LICENSE)。
- 刷写 `BOOTIMG`、`EBR1` 或分区文件系统存在变砖与数据丢失风险。请务必先完成全字库 Readback 备份，仅在拥有合法所有权的设备上测试，一切风险由使用者自行承担。
- 本项目与好记星、联发科（MediaTek）、Google 或 LineageOS 无任何官方关联。
