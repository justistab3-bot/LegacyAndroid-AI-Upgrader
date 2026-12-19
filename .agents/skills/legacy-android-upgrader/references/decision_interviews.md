# 交互式问答闸门模板（`ask_question`）

本文件提供 6 个标准阶段闸门（**Gate A–F**）与 1 个异常决策闸门（**Gate X**）。Agent 在抵达对应阶段时，必须主动调用 `ask_question`（如宿主无此工具，则用等价编号纯文本询问），**绝不替人类做产品/功能/硬件方向假设**。

> 格式说明：以下 JSON 片段直接对应 `ask_question` 的 `questions` 参数数组；推荐项放第一位并带 `(Recommended)` 前缀，不手写序号或 `"Other"` 项。

---

## Gate A（Phase 0 入口）：现状与升级方向确认

```json
[
  {
    "question": "目标设备当前的调试与备份状态是？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 已有原厂全字库 Readback，但还没有 Root ADB（从 Phase 0 解锁 BOOT 开始）",
      "已有 Root ADB，且原厂 Readback 已只读备份（直接进入 Phase 1 基线采集）",
      "暂时没有真机在手，先基于固件分析可行性与制定方案"
    ]
  },
  {
    "question": "是否有同平台/同外形的 Android 8+ 兄弟机型固件可供应用层或参数参考？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 没有，仅使用原厂 Readback + 开源 Android 8.1 同架构底包",
      "有同平台高版本兄弟机固件（仅参考/提取 APK 与配置，不盲刷内核驱动）"
    ]
  },
  {
    "question": "期望的升级验证策略是？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 先无损 RAM/临时容器验证全部硬件，人工签字后再永久固化",
      "已有备用测试机，可在核对后尽快验证并固化（仍保留救砖镜像）"
    ]
  }
]
```

---

## Gate B（Phase 1 完成）：真实物理硬件清单核对

在编写任何驱动 Shim 前，请人类勾选设备**实际物理拥有**的外设（避免给不存在的硬件浪费时间）：

```json
[
  {
    "question": "请勾选目标机实际物理拥有的硬件外设（仅针对勾选项做适配与测试）",
    "is_multi_select": true,
    "options": [
      "Wi-Fi",
      "蓝牙",
      "扬声器外放",
      "麦克风录音",
      "3.5mm 耳机接口",
      "扫描头/前置摄像头",
      "后置拍照摄像头",
      "扫描补光灯",
      "后置拍照闪光灯",
      "TF / MicroSD 卡槽",
      "实体返回键/主页键/扫描键"
    ]
  },
  {
    "question": "设备 eMMC 实测读写速度偏慢时，倾向如何开展 Phase 3–4 调试？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 尽量减少整包写入，优先在 tmpfs/最小子集快速迭代并集中验证",
      "正常挂载完整系统分区进行调试"
    ]
  }
]
```

---

## Gate C（Phase 3 屏幕点亮后）：屏幕方向与握持习惯

```json
[
  {
    "question": "当前屏幕显示方向与默认握持习惯是否匹配？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 方向正确，保持当前默认方向",
      "画面反了（180°），需要改默认横屏/右手握笔方向（静态 RRO Overlay）",
      "需要改为竖屏默认（rotation=0），应用按需旋转",
      "还有花屏、偏色、触摸轴反转或偏移，先继续修显示与触摸"
    ]
  }
]
```

**分支规则**：
- 选「画面反了」→ 使用 `userspace-shims/d60_rotation_overlay/` 构建静态 RRO Overlay（基于目标机 Oreo `framework-res.apk`），设定 `mLandscapeRotation`（如右手握笔 `ROTATION_270` / `3`）。
- 选「还有花屏…」→ 立即留在 Phase 3，先排查 `private_handle_t` `stride`、`pixelformat`、RGB 偏移与触摸 `.idc`/`.kl`。

---

## Gate D（Phase 4 完成，硬阻断闸门）：全硬件人工物理签字

**严禁跳过此闸门进入 Phase 5！**

```json
[
  {
    "question": "请逐项人工物理核对以下硬件，勾选已确认工作正常的项目",
    "is_multi_select": true,
    "options": [
      "显示清晰无花屏 + 触摸与背光调节正常",
      "Wi-Fi 能搜网并稳定联网",
      "蓝牙可开启并正常扫描",
      "外放音量正常且无明显底噪",
      "麦克风录音清晰可用",
      "全部摄像头预览与实际拍照保存（含连续拍第二张）均正常",
      "补光灯开关正常",
      "物理按键（电源/音量/返回/扫描键）响应正常",
      "拔掉 USB 数据线不死机、电量显示合理",
      "关机与重启流程正常",
      "TF / MicroSD 卡槽识别正常"
    ]
  },
  {
    "question": "如果有未勾选或尚存小瑕疵的硬件，你希望如何处理？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 全部已确认通过，可以进入 Phase 5（厂商功能移植与打磨）",
      "先停留在 Phase 4，优先修复我指出的异常硬件",
      "个别非核心瑕疵可接受/跳过，先继续进入 Phase 5"
    ]
  }
]
```

---

## Gate E（Phase 5 入口）：厂商应用选择性移植与系统打磨

```json
[
  {
    "question": "原厂软件与资源的移植策略是？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 选择性最小移植：仅保留核心功能（如中英文扫描、离线词典、TTS），丢弃微课与第三方 OEM",
      "尽量完整保留原厂核心生态应用",
      "不移植任何原厂应用，保持纯净 Android 8.1 / LineageOS"
    ]
  },
  {
    "question": "希望移除哪些无关的原生系统应用？（务必自动保留 ContactsProvider）",
    "is_multi_select": true,
    "options": [
      "电话 (Dialer)",
      "短信 (messaging)",
      "电子邮件 (Email / Exchange2)",
      "通讯录 (Contacts)",
      "音乐 (Eleven)",
      "音效 (AudioFX)"
    ]
  },
  {
    "question": "打开原生相机时默认使用哪颗镜头？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 后置拍照摄像头（如 OpenID:1）",
      "前置/扫描头摄像头（如 OpenID:0）",
      "保持系统默认"
    ]
  },
  {
    "question": "默认桌面与向导策略是？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 禁用 SetupWizard，默认锁定原生桌面（Trebuchet），确保 Home 键可退出全屏应用",
      "保留厂商自定义桌面作为默认 HOME",
      "保留 SetupWizard 首次开机向导"
    ]
  }
]
```

---

## Gate F（Phase 6 入口）：永久固化、分区扩容与开机动画

```json
[
  {
    "question": "确认是否现在执行永久固化（写入 SYSTEM/BOOTIMG 并关闭自动回退，但保留 /cache 救砖开关）？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 确认永久固化（保留 /cache/d60-oreo/DISABLE 与救砖镜像）",
      "暂不永久固化，继续保持无损调试态"
    ]
  },
  {
    "question": "存储分区策略（是否通过修改 EBR1 / 分区表扩大 USRDATA）？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 缩小 SYSTEM/CACHE 冗余空间，尽量多给 USRDATA（先备份原厂 EBR1 并校验 e2fsck）",
      "保持现有分区大小不变，不改动 EBR1"
    ]
  },
  {
    "question": "系统开机动画策略是？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 启用原生 LineageOS 开机动画，按屏幕宽度等比缩放（ZIP_STORED）并在启动早期拉起",
      "保持精简黑屏/无开机动画以换取最简启动链",
      "使用我稍后提供的自定义 bootanimation.zip"
    ]
  }
]
```

---

## Gate X（任意阶段遇到分叉/连续失败两次）：排错方向决策

当某个子系统出现多种可行方案，或同一修复假设失败两次时，立即停下来问：

```json
[
  {
    "question": "当前子系统 <子系统名> 遇到阻塞（<一句话实证现象>），希望优先采用哪条路线？",
    "is_multi_select": false,
    "options": [
      "(Recommended) 继续用子命名空间隔离原厂 HAL + 补齐最小零 DT_NEEDED Shim（已验证成功率最高）",
      "改用开源/兄弟机替代实现或降级兼容模式",
      "暂时 stub/关闭该非核心功能，先推进主线完成后再回头攻关"
    ]
  }
]
```
