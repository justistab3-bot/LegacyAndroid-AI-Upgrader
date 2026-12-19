# MT6582 Linux 3.10.54 无源码二进制内核增补指南

本目录存放了在**没有原厂内核源码**的前提下，直接对好记星 D60（MT6582，ARM32，Linux 3.10.54）闭源 `BOOTIMG` 内核实施二进制增补（Append Image）的完整脚本、元数据与源码。

> [!IMPORTANT]
> 本目录脚本保留了 D60 实机验证通过的精确常量（包括 `E:\好记星D60`、`E:\M8` 本地路径以及示例设备序列号 `M60202407004231` 与 `RESCUE_SHA`）。移植到**另一台 MT6582 或其他 ARM32 Linux 3.10 设备**时，严禁直接复用地址或 ABI 偏移，必须先执行 `analyze_d60_kernel.py` 并重新从目标机反汇编提取全部常量！

---

## 为什么 Android 5.x (Linux 3.10) 不能直接跑 Android 8.1+？

Android 8.0 引入 Project Treble 后，用户态对内核提出了三个硬性要求：

1. **多域 Binder**：除 `/dev/binder` 外，必须同时存在 `/dev/hwbinder`（HIDL）与 `/dev/vndbinder`（Vendor IPC）。
2. **Scatter-Gather 事务**：`BC_TRANSACTION_SG` / `BC_REPLY_SG`（以及对应的 `BINDER_TYPE_PTR` / `BINDER_TYPE_FDA`）。原厂 3.10.54 Binder 不支持，HIDL 一启动就会失败。
3. **SELinux 策略版本兼容**：Linux 3.10 内核仅支持最高 `policy version 28`，直接塞入 Oreo 的高版本策略会被拒绝。我们在用户态采用 `sepolicy28` 加载并置于 `permissive`。

---

## 二进制增补流水线（全链路）

```text
原厂 BOOTIMG.img (6 MiB, MTK 512B header)
   │
   ├── 1. analyze_d60_kernel.py
   │      从 zImage 解析 XZ 流边界、尾部元数据表、prefix_pointers、
   │      7 处 PIC 字面量池引用以及 live kallsyms 关键符号地址
   │      → metadata/d60-decoder-layout.json
   │
   ├── 2. 人工/AI 反汇编验证 ABI → src/d60_abi.h
   │      提取 task_struct / cred / signal_struct / sighand_struct / inode 精确偏移
   │      与 D60 原厂 Binder 的页分配函数、zonelist 地址、PAGE_KERNEL 标志
   │
   ├── 3. build_d60_payloads.py (freestanding ARMv7)
   │      使用 ziglang cc -target arm-freestanding-eabi -mcpu=cortex_a7 -ffreestanding
   │      分别编译 Stage 1 探针 (probe_d60.c) 与 Stage 2 多域 Binder (binder_d60.c)
   │      并针对目标机 kallsyms.txt 重定位到 APPEND_BASE = 0xc0d62000
   │
   ├── 4. build_d60_append_image.py
   │      将编译产物追加至解压后的 Image 尾部 (0xc0b9b890 -> 扩展镜像)，
   │      修正 zImage 头/尾/PIC 引用偏移，把原厂 binder_initcall_slot (0xc0af2778)
   │      重定向到 d60_binder_init()，重新 XZ 压缩并打包进 <= 6 MiB BOOTIMG
   │
   ├── 5. Unicorn 仿真预检门禁（未通过禁止刷机！）
   │      - emulate_d60_decoder.py     验证整段新 zImage 解压后与预期扩展镜像逐字节一致
   │      - emulate_d60_binder_open.py 仿真执行 d60_binder_init / open 验证无越界或崩溃
   │
   └── 6. install_d60_checked.py + restore-baseline.sh
          检查 /cache/d60_rescue_boot.img 校验值 → 刷入 /dev/bootimg → 全量回读校验
          → 重启验证（带自动回退兜底），先跑 probe 再跑 binder！
```

---

## D60 (Linux 3.10.54) 关键实测常量速查

以下数值均来自 `metadata/d60-decoder-layout.json` 与 `src/d60_abi.h`：

### 1. zImage / 解压器布局
- `base`: `0xc0008000`
- `stock_zimage_bytes`: `3,704,368` B
- `stock_image_bytes`: `12,138,640` B（`image_end_va = 0xc0b9b890`）
- `xz_start`: `0x3d2c`，`old_xz_tail`: `0x3885f4`，`tail_len`: `60`
- `APPEND_BASE`: `0xc0d62000`（`_end = 0xc0d61cc4` 按 `0x1000` 向上对齐）
- `pic_refs`: 7 处 PIC 字面量池引用全部指向 `0x388604`，重压缩长度变化后必须全部平移修正
- `binder_initcall_slot`: `0xc0af2778`（原值 `binder_init = 0xc0aa8f1c`）
- 参照符号：`ion_init = 0xc0aa8ea0`、`ashmem_init = 0xc0aa9a04`、`arm_memblock_init = 0xc0a8746c`

### 2. 原厂结构体字段 ABI 偏移 (`src/d60_abi.h`)
| 访问表达式 | 目标机精确偏移/实现 |
| --- | --- |
| `task_struct->pid` | `*(pid_t *)(t + 0x268)` |
| `task_struct->group_leader` | `*(struct task_struct **)(t + 0x288)` |
| `task_struct->cred->euid` | `*(kuid_t *)(*(void **)(t + 0x354) + 0x14)` |
| `task_struct->signal->rlim[n].rlim_cur` | `ACCESS_ONCE(*(unsigned long *)(*(void **)(t + 0x40c) + 0x168 + n * 8))` |
| `unlock_task_sighand(t, &flags)` | `spin_unlock_irqrestore(*(void **)(t + 0x410) + 0x504, flags)` |
| `inode->i_private` | `*(void **)(i + 0x154)` |
| `kzalloc(size, flags)` | `__kmalloc(size, flags \| __GFP_ZERO)`（避免依赖原厂 slab cache 索引） |
| `alloc_page(GFP_KERNEL\|__GFP_HIGHMEM\|__GFP_ZERO)` | `__alloc_pages_nodemask(0x80d2, 0, (struct zonelist *)0xc0b96540, NULL)` |
| `PAGE_KERNEL` | `__pgprot(*(unsigned long *)0xc0b9bd1c \| 0x200)` |

### 3. `binder.c` 最小化适配点 (`metadata/d60-binder-adaptations.json`)
共 16 项精确文本替换，核心包括：
- 引入 `d60_abi.h`，替换 `current->pid`、`group_leader`、`euid`、`rlimit`、`unlock_task_sighand`、`inode->i_private`、`kzalloc`、`alloc_page`、`PAGE_KERNEL`。
- 将 `binder_devices_param` 硬编码为 `"binder,hwbinder,vndbinder"`。
- 将 `static int __init binder_init(void)` 改为导出符号 `int d60_binder_init(void)` 并移除 `device_initcall(binder_init);`，由离线构建器直接改写 `binder_initcall_slot`。

---

## 实机硬件验证结果（`metadata/binder-checks-hardware.json`）

```text
/dev/binder    version rc=0 protocol=7 errno=0 | mmap=0xb6eb9000 | SG rc=0 consumed=48/48 | close OK
/dev/hwbinder  version rc=0 protocol=7 errno=0 | mmap=0xb6ea6000 | SG rc=0 consumed=48/48 | close OK
/dev/vndbinder version rc=0 protocol=7 errno=0 | mmap=0xb6e42000 | SG rc=0 consumed=48/48 | close OK
policy version=28 bytes=283747 write=283747 errno=0
```

---

## 移植到其他 MT6582 / ARM32 3.10 设备的适配清单

1. **前置条件**：拿到带 Root ADB 的基线 `BOOTIMG` 并导出实时 `/proc/kallsyms` 与 `BOOTIMG` 原厂镜像；验证 `/cache/d60_rescue_boot.img` 等效救砖镜像可用。
2. **重跑布局分析**：修改 `analyze_d60_kernel.py` 的输入路径，确认新的 `xz_start`、`old_xz_tail`、`tail_words`、`prefix_pointers`、`pic_refs`、`binder_initcall_slot` 与 `image_end_va`。
3. **反汇编核对 `d60_abi.h`**：用 Capstone 反汇编新内核的 `binder_open`、`binder_ioctl`、`binder_thread_write`、`binder_update_page_range`、`binder_init`，逐个确认 `0x268`、`0x288`、`0x354`、`0x40c`、`0x410`、`0x154`、`0xc0b96540`、`0xc0b9bd1c` 等常量（同代 MT6582 3.10.54 通常接近，但**必须实证核对，不可盲抄**）。
4. **先编译并实机验证 `probe_d60.c`**：确保尾部追加机制本身能被 bootloader 解压并回调 `initcall` 且重启后 root ADB 稳定存活，再推进到 `binder_d60.c`。
5. **严守仿真门禁**：`emulate_d60_decoder.py` 与 `emulate_d60_binder_open.py` 未通过前，绝对禁止写入 `/dev/bootimg`。
