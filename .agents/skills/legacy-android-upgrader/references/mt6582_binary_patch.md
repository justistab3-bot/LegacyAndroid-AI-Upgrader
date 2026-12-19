# MT6582 Linux 3.10.54 二进制内核增补执行清单

对应代码目录：[kernel-patch-mt6582-3.10.54/](../../../../kernel-patch-mt6582-3.10.54/README.md)。

## 何时需要执行本流程
目标机内核 `< 4.4`（典型为 Android 4.4/5.x/6.x 的 Linux `3.10.x`），缺少：
- `/dev/hwbinder` 与 `/dev/vndbinder` 多域节点；
- `BC_TRANSACTION_SG` / `BC_REPLY_SG`（Scatter-Gather 事务）。

## 必须逐项完成的 6 步门禁

1. **提取布局 (`analyze_d60_kernel.py`)**：
   - 输入：只读原厂 `BOOTIMG.img` + 实时 `/proc/kallsyms`。
   - 确认并落盘 `decoder-layout.json`：`base`、`stock_zimage_bytes`、`stock_image_bytes`、`image_end_va`、`xz_start`、`old_xz_tail`、`tail_len`、`tail_words`、`prefix_pointers`、`pic_refs`（D60 共 7 处指向 `0x388604`）、`binder_initcall_slot`。
2. **反汇编核对 `abi.h`（绝不盲抄 D60 常量）**：
   - 反汇编目标机 5 个原厂函数：`binder_init`、`binder_open`、`binder_ioctl`、`binder_thread_write`、`binder_update_page_range`。
   - 逐项核实以下偏移/常量并写入专属 `abi.h`：
     - `task_struct->pid`（D60: `0x268`）
     - `task_struct->group_leader`（D60: `0x288`）
     - `task_struct->cred` + `cred->euid`（D60: `0x354`, `0x14`）
     - `task_struct->signal` + `rlim[n].rlim_cur`（D60: `0x40c`, `0x168 + n*8`）
     - `task_struct->sighand` + `siglock`（D60: `0x410`, `0x504`）
     - `inode->i_private`（D60: `0x154`）
     - `__kmalloc`（替换 `kzalloc` 加 `__GFP_ZERO`，避开 slab cache 索引）
     - `__alloc_pages_nodemask` 参数及 `zonelist` 地址（D60: `0x80d2, 0, 0xc0b96540, NULL`）
     - `PAGE_KERNEL` 基址与位掩码（D60: `*(unsigned long *)0xc0b9bd1c | 0x200`）
3. **编译 freestanding ARM 负载 (`build_d60_payloads.py`)**：
   - 编译器：`ziglang cc -target arm-freestanding-eabi -mcpu=cortex_a7 -marm -msoft-float -ffreestanding -fno-builtin -fno-pic -fno-stack-protector -nostdinc -O2`。
   - 对齐至 `APPEND_BASE = align(_end, 0x1000)`（D60: `0xc0d62000`）。
   - 先编 **Stage 1 `probe_d60.c`**，通过后再编 **Stage 2 `binder_d60.c`**（注册 `"binder,hwbinder,vndbinder"`，移除 `device_initcall`）。
4. **重打包 `BOOTIMG` (`build_d60_append_image.py`)**：
   - 重定向 `binder_initcall_slot` 到新增函数，更新 zImage 尾部表、`prefix_pointers` 及全部 `pic_refs`，重压缩为 XZ 并确保总镜像 `<= 分区上限`（D60: `6 MiB`），且保留自动回退到 `/cache` 基线镜像的逻辑。
5. **Unicorn 仿真门禁（未过禁止刷机）**：
   - `emulate_d60_decoder.py`：`returned == True`、`output_matches_entire_extended_image == True`、`errors == []`。
   - `emulate_d60_binder_open.py`：`passed == True`。
6. **真机带回退验证 (`install_d60_checked.py`)**：
   - 先核对 `/cache` 救砖镜像 SHA-256 → 刷入 `/dev/bootimg` → 全量回读比对 SHA-256 → 重启。
   - **Pass 标准**：`/dev/binder`、`/dev/hwbinder`、`/dev/vndbinder` 均返回 `version rc=0 protocol=7 errno=0`、`mmap` 成功、`SG rc=0 consumed=48/48`、`close` 正常；`sepolicy28` 成功写入 `/sys/fs/selinux/load`（`errno=0`）。
