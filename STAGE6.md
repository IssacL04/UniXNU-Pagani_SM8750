# Stage 6–7：一加 13T 存储、用户态与系统界面

更新：2026-10-28。**第 50 版已获真机确认：跳过 Setup 进入锁屏，电源键短按亮灭屏、长按打开关机界面；触控初始化失败。** 第 51 版首次 SPI 读取超时，触控仍无响应。第 53 版已完成构建、镜像回验及临时启动，实机读数确认 FIFO 接口关闭，首次 SPI 传输仍超时。第 54 版 SE DMA 候选已通过完整构建、镜像回验及临时启动，实机首次读取返回全零协议头并报 `-71`，触摸 HID 尚未启动。第 55 版实测确认首个四字节 SE DMA 读取完成，返回值仍全零，协议报 `-71`，触控仍无响应。Android 只读基线已取得：两路触控电源启用、存在有效 `a5` 数据，原厂片选延时为 50。第 56 版已补齐电源请求及片选延时，通过主机回归、云端完整构建和本地产物核对。用户随后连接 fastboot，配套启动镜像已组装并回验，临时启动的 Sending/Booting 均返回 OKAY，未刷写分区；实测已读到有效 TouchComm v1 报头，按下/抬起会改变触点掩码，HID 报告返回 0；上下滑动和关机界面的“取消”均无响应。第 57 版已改为独立触屏身份并补齐限定匹配、绑定检查和事件分发诊断，主机回归、云端完整编译与本地产物核验通过，内核已下载；临时启动后用户确认触摸可用。用户随后连接 fastboot，配套第 57 版镜像已完成组装和回验，临时启动 Sending/Booting 均为 OKAY；用户反馈“触摸可以了”，具体诊断读数尚未提供，未刷写分区。

第 59、60 版八核测试均发生调度器 ticket-lock panic。第 60 版完整调用栈定位到 Clutch 跨调度集合取任务后重复加锁；第 62 版让全部八核共享一个调度集合，保留真实硬件拓扑。完整构建与实际二进制核验已通过，配套镜像 `out/oneplus13t/boot/stage7-run-62/boot.img` 已组装并回验。用户连接 fastboot 后，Sending/Booting 均返回 OKAY，随后实测在显示 slot 345 处 panic；原版调用点位于交换等待五秒超时后的 TimingEnable 查询。接管争锁回归已复现并修复，第 63 版完整构建、最终显示 vtable 与配套产物核验均通过；新启动镜像已组装并回验，fastboot 临时启动 Sending/Booting 均为 OKAY，总计 2.791s，用户随后确认进入系统且触摸正常，`reg=8 online=8 T=ff I=ff`，RAM 为 4096 MiB；长期稳定性和跨核通信压力测试仍未验证。已确认基本触摸可用的第 57 版和各轮诊断镜像继续保留；亮度及长期稳定性仍未验证。当前概况见 [README](README.md)，分项证据见 [porting.toml](porting.toml)。下文按时间保留各轮诊断与后续修复，最新结果见末尾。

## iPadOS 输入

`board.toml` 已选择上游移植路线固定的 iPadOS 17.7.11（21H461，iPad7,1 / j120ap）Apple 恢复包，并固定 OS 与 SystemOS DMG 的 SHA-256。2026-10-23 通过 Apple CDN 的实际 BuildManifest 核对了版本、机型及 Erase identity；OS 为 `044-76040-038.dmg`（5,157,406,069 字节），SystemOS 为 `044-76034-038.dmg`（3,303,014,400 字节）。两份下载均通过固定哈希校验，保存在 `out/ipsw/21H461/`。版本核对日志为 `out/oneplus13t/logs/stage6-ipados-17.7.11-info.log`。

本地使用 Apple LZFSE 和 [dmg2img 的完整 LZFSE 块解码版本](https://github.com/citruz/dmg2img/commit/88295c834532310764f8883ae81328999118aad0) 转换 OS，原始磁盘为 6,077,580,800 字节。六个 UDIF 分段 CRC、主备 GPT 的 header/表 CRC、两份分区项一致性和 APFS 容量全部通过；UDIF ignore 块按格式排除在分段 CRC 之外，转换结果对应范围为零。SystemOS 本身就是原始 APFS，直接保留。通过项目现有 manifest 写入代码封装后，根镜像位于 `out/oneplus13t/unixnu-root/unixnu-root.img`，共 9,382,658,048 字节（8.74 GiB），适合 64 GiB 的 `unixnu` 分区。OS/SystemOS 窗口完整读回 SHA-256、manifest 哈希及生产 NativeUfs 解析器检查通过，解析器输入为真机采集 GPT 加本地镜像。配套 `unixnu-root.json` 记录实际布局、哈希、转换来源及 `hardware_tested=false`；构建日志为 `out/oneplus13t/logs/stage6-root-image-build.log`。本轮未使用 macOS hdiutil，也未验证真机 APFS 挂载。

DeviceTree、两份 trust cache 和原始 KernelCache 也已从同一恢复包提取。`out/ipsw/21H461/kernelcache.decompressed` 为 46,415,872 字节，SHA-256 为 `f18b4df865405f2a287b84977d7aca745e056d656d9fc9df1662970ce2969de7`，与参考移植固定值一致。该输入已用于第 24 次候选的 kext 预链接，运行时接口兼容性仍待真机验证。

使用 [apfsutil](https://github.com/sgan81/apfs-fuse)（`66b86bd525e8cb90f9012543be89b1f092b75cf3`，本地仅补 `<cstdint>` 头文件）只读解析了两份磁盘文件，未挂载文件系统：OS 为 System 角色、UUID `04769D26-2CA0-4825-B443-E2E5F88300F2`，SystemOS UUID 为 `8846FE78-2910-4297-AF97-D59BB6F8FC16`。日志位于 `stage6-os-apfs-volumes.log` 与 `stage6-systemos-apfs-volumes.log`。

已用现有 VerifiedRoot 工具生成两份本地签名策略，位于 `out/oneplus13t/unixnu-root/policies/{OS,SystemOS}/`。两份策略共用本地生成的 RSA-3072 信任锚，绑定上述实际卷 UUID、镜像大小与完整哈希。现有 C 校验器通过真实 RSA 签名和全部数据块校验：OS 为 1,483,785 块，SystemOS 为 806,400 块；结果与根镜像窗口 SHA-256 一致。私钥仅保存在本地缓存，未上传。配套 `verification.json` 明确记录 `host_only=true`、`boot_root_authenticated=false` 和 `hardware_tested=false`；日志为 `out/oneplus13t/logs/stage6-root-policy-build.log`。第 24 次内核嵌入云端独立生成并验证的同一镜像策略；本地策略继续保留，手机上的根镜像无需重刷。

第 24 次内核的模式 12 真机照片已确认只读卷发布与 APFS 卷发现。完整 NativeUfs 类、匹配的 Apple APFS/IOStorageFamily、软件 AES 和逐块签名策略已通过这段实际读取路径。随后 UUID 匹配与第 26 次真机审计又确认了根卷挂载和只读设备认证绑定。第 27 次候选移除已完成的模式 12 和根卷审计停机点，接入 trust cache、受限平台 provider 与 owner root 接受；完整运行结果仍待验证。手机硬件配置继续使用 13T 的实际地址，内存由 DarwinBoot 实际分配。

## 设备与分区

本项目固定使用 Windows 工具目录 `D:\Software\AndroidTools\UOTAN\UotanToolbox\Bin\platform-tools`。在 WSL 中对应 `/mnt/d/Software/AndroidTools/UOTAN/UotanToolbox/Bin/platform-tools`。2026-10-22 已通过其中的 ADB 连接 PKX110，取得 root 读取权限。

| 项目 | 已读取的值 |
| --- | --- |
| 根卷目标 | GPT 名称 `unixnu`，`/dev/block/sda16` |
| 容量 | 68,719,476,736 字节，即 64 GiB |
| UFS LUN / 逻辑块大小 | LUN 0 / 4096 字节 |
| 首、末 LBA | 44,928,768 / 61,705,983，均包含 |
| Android userdata | `/dev/block/sda15`，LBA 4,020,972 至 44,928,767 |
| GPT | 主、备 header 和分区表 CRC 通过，分区项一致 |
| unixnu 首块 | 4096 字节全零；检查时没有挂载 |
| Android UFS 状态 | UFS 4.0，六个 LUN，HS-G5、双通道、Rate B |

只读采集保存在本地 `sysinfo/stage6-20261022/`：主、备 GPT、`unixnu` 首块、几何信息和 Android UFS 状态。该目录不上传。Android 采集值作为对照；第 20 次候选后续照片已独立确认 XNU 读取到相同分区边界及首块头部零值。

启动内核继续使用 boot 镜像路径。本轮根卷镜像命名为 `unixnu-root.img`，目标分区为 `unixnu`；通用工具默认输出名仍为 `userdata-root.img`。根卷、后续 Data 持久化与诊断落盘都应限定在这个新分区；本阶段关闭持久写入。

## 已完成的本地适配

- `patches/native-ufs-sm8750.patch` 基于 NativeUfs `af785c1777161a62931425c2faaa536ce0bebd5b`，补齐 SM8750 GCC 偏移、时钟检查、MCQ 拒绝、LUN 容量枚举和精确分区选择。SM8750 根目标固定为 `unixnu`，找不到时停止。
- 只读构建关闭 Data/日志写窗口，并在 SCSI 入口拒绝写命令。探测模式保留共享的传输、GPT、manifest 和 SMMU 代码，不依赖尚未预链接的 IOStorageFamily。
- `unixnu --prepare` 将设备补丁应用到独立缓存，补丁摘要参与缓存名称。
- 镜像生成器使用 `[userdata].partition` 输出部署命令，13T 配置指定 `unixnu` 及实测 64 GiB 范围。
- 主机 ASan/UBSan 检查通过：时钟门控、LUN 枚举、SCSI/队列故障、MCQ 拒绝、写入拒绝、GPT/manifest、实际采集 GPT、SMMU 和跨块读取。实际 ADT/设备树核对及源码隔离测试通过。

寄存器来源为原机 `sysinfo/live.dtb` 与本地 OnePlus 源码：`gcc-sun.c` 所在内核提交 `745702d5ed2c0435f2b1d3bb78bc4f48422d4191`，设备树提交 `6a196f79f77acd55cf302e1696c038e4cad99254`。UFS 为 `0x1d84000/0x3000`，apps SMMU 为 `0x15000000/0x100000`，stream ID 为 `0x60`。AHB、UniPro、ICE、PHY AUX、聚合 AXI 等时钟偏移与 SM8550 不同。

## 当前断点与下一步

1. 第 20 次候选已通过只读 GPT/首块检查，先保留这一可复现基线。模式 10 主动停止是设计行为，无需为了消除该 panic 修改传输代码。
2. 根镜像已通过 Fastboot 写入 `unixnu`，模式 11 真机照片确认 `manifest status=0 windows=2`，两个窗口均为 `read=1`，偏移、大小及 manifest 内哈希字段与本地输入一致。已完成窗口首块读回，尚未进行手机侧全镜像哈希验证。
3. 第 31 次已越过 SystemOS copyout 停点并启动用户态服务，tzinit PID 17 退出状态为 30；第 33 次进入 watchdogd PID 144，停于 SIGTRAP。第 34 次在 RAM Data 中停用该任务后，用户观察到持续运行十多分钟，尚无图形界面。
4. 按 bring-up.md 的目标，根卷挂载与原版 `launchd` 启动已经通过，当前进入阶段 7。第 39 次加入更大内存与 Data、软件刷新、HID 匹配和固定用户态兼容规则后，用户确认进入系统图形界面；触摸无响应。下一步适配触摸控制器和 HID 事件上报，再验证向导与应用交互；长期稳定性仍待验证。

## 真机寄存器结果与第二轮启动

[第 11 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39835493916)以 `3d7f658` 构建成功，产物位于 `out/oneplus13t/actions/run-11/`。最终 Mach-O 已包含 NativeUfs；独立内核与 FAT 内核一致，内核和 payload 哈希与云端报告一致。该镜像配置为 `native-ufs-probe=2`，只读 GCC/UFS 寄存器后通过诊断 panic 页面显示结果。

完整镜像位于 `out/oneplus13t/boot/stage6-run-11-registers/boot.img`，大小 15,216,640 字节；v4 头、内嵌 64 MiB 负载、UEFI 与原机 DTB 解包比对通过。类型记录由 1,265 增至 1,266，参与分池的记录由 1,118 增至 1,119；使用同版 XNU 原始预算函数重放，`kt_fixed_zones=240` 最大槽位仍为 30，ASan/UBSan 检查通过（当前沙箱禁用 LeakSanitizer）。已对序列号 `3B15BB01BAT00000`、槽位 B 执行临时启动，fastboot 的 Sending 和 Booting 均返回 OKAY；日志为 `out/oneplus13t/logs/stage6-run-11-fastboot.log`。后续照片已确认内核显示探测结果，见下节。诊断 panic 后停住是探测模式的预期行为。

用户提供的第 11 次镜像照片已显示 `NATIVE_UFS inspect`，停点为 `PE_lockdown_iokit`；此前未记录 fatal exception。这是模式 2 主动触发的诊断 panic。

| 字段 | 屏幕值 |
| --- | --- |
| `hc_read` | `1` |
| `cap` / `ver` | `d5c7031f` / `00000400` |
| `axi` / `ahb` / `aggre` | `08000001` / `88000003` / `08000001` |
| `hcs` / `hce` | `0000010f` / `00000001` |
| `memcfg` / `rsr` / `ahit` | `00000000` / `1` / `0` |
| `utrlba` | `d6523000` |

这些值确认时钟检查允许访问控制器、HCE 已启用，MCQ 当前未启用。页面的 `root=unixnu` 仅表示配置选择，尚不代表 GPT 查找成功；`root: not entered` 表示尚未进入 BSD 根设备阶段。

已将默认探测切换为模式 10，复用同一内核生成 `out/oneplus13t/boot/stage6-run-11-gpt/boot.img`。FAT 配置读回一致、内核逐字节未变、boot 镜像解包比对通过。设备恢复 Android 后再次临时启动，Sending 和 Booting 均返回 OKAY；日志为 `out/oneplus13t/logs/stage6-run-11-gpt-fastboot.log`。

后续照片显示早期日志停在 `[XNU] pmap_steal`，用户确认超过一分钟无变化，屏幕没有 panic 正文或 UFS 结果。再次从两份完整 boot 镜像中提取内核及 ADT，二者分别逐字节一致；只有菜单标题和探测参数变化。当前证据无法确定具体卡点，也不能据此认定 UFS 传输故障。

同版 XNU 的 `pmap_steal` 是初始化阶段名。最终内核中的相关回调地址为 `socd_client_init=0xfffffff0079cfa60`、`vm_map_steal_memory=0xfffffff0079d9cb8`、`cpu_data_startup_init=0xfffffff0079f3d24`、`bump_static_counter=0xfffffff00772e0a0`。已有 `startup_debug=1` 可打印回调地址及阶段返回；`vm_mem_bootstrap` 的内部事件原本没有输出到屏幕，需补检查点。

已生成并临时启动 `out/oneplus13t/boot/stage6-run-11-gpt-startup/boot.img`，仅增加详细日志和调整菜单标题，内核与 ADT 不变；配置读回和完整镜像解包验证通过。Sending 和 Booting 均返回 OKAY，日志为 `out/oneplus13t/logs/stage6-run-11-gpt-startup-fastboot.log`。照片已显示四个回调依次执行并打印 `reached phase 5`；目前停点在后续 VM 初始化范围。

再次临时启动未经修改的 `stage6-run-11-registers/boot.img` 作对照，用户反馈仍停在 `pmap_steal`。因此现有证据不支持把问题归因于模式 10；根因尚未确定。对照启动日志为 `out/oneplus13t/logs/stage6-run-11-registers-control-fastboot.log`。

新增 `zzzzzz-vm-bootstrap-progress.patch` 复用 BootProgress，显示 VM 顶层步骤、页哈希桶分配、每次早期映射的起始地址及大小、页描述符分配和初始化/释放的边界。只增加诊断输出，保留内存容量、分配和映射逻辑。补丁包含在设备适配总补丁中，默认继续使用只读 UFS 模式 10 和 `startup_debug=1`。

[第 12 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39841189570)以提交 `04fd62a` 成功构建，源码隔离、只读存储与 panic 参数检查通过。产物位于 `out/oneplus13t/actions/run-12/`。已核对云端哈希、FAT 中的实际配置和内核，确认新增 VM 诊断字符串进入最终 Mach-O。参与分池的 1,119 条记录与 run-11 一致，`kt_fixed_zones=240` 仍使用此前已校验的最大 30 槽位；ADT 仅随机种子改变，硬件与内存属性一致。

完整镜像为 `out/oneplus13t/boot/stage6-run-12-vm-trace/boot.img`（15,216,640 字节），封装与解包比对通过。已在设备 Fastboot 状态下临时启动，Sending 和 Booting 均返回 OKAY；日志为 `out/oneplus13t/logs/stage6-run-12-vm-trace-fastboot.log`。

用户随后提供的照片确认：初始空闲页为 59,800，`vm_page_buckets` 的 `0x40000` 字节映射和锁数组的 `0x10000` 字节映射均返回；`vm_tag_init` 已返回并进入 `pmap_startup`。最后显示 `VM page array allocation`，数组含 59,028 项，申请 `0x2b3bc0` 字节（约 2.70 MiB），起始 VA 为 `0xfffffff03a6ce000`，分配前仍有 59,720 个空闲页；没有出现对应的 `VM steal mapped`。因此当前停点在 `pmap_steal_memory_internal` 的数组映射范围，尚不能区分页表扩展、锁等待或单页映射。

下一轮保持分配逻辑不变，仅在该数组路径记录每一页的 VA/PA，并记录早期 `pmap_expand`、页表页分配和 PTD 分配边界。若页表扩展发生，原始 XNU 会调用依赖 VM 空闲链表的分配器；当前仍在建立 VM 数据结构，这是一条待验证的依赖路径。根因尚未确认，未据此扩大内存窗口或改动分配器。

[第 13 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39843893411)以提交 `b67df75` 成功构建并通过全部检查，产物为 `out/oneplus13t/actions/run-13/`。实际 Mach-O 已包含逐页映射、页表扩展及 PTD 分配日志；云端/本地哈希、FAT 内核和配置均一致。分池输入仍为 1,266/1,119 条，ADT 与 run-12 仅随机种子不同。已生成 `out/oneplus13t/boot/stage6-run-13-vm-pages/boot.img`（15,216,640 字节），封装验证通过，并对已恢复 Fastboot 的设备临时启动，Sending 和 Booting 均返回 OKAY。日志为 `out/oneplus13t/logs/stage6-run-13-vm-pages-fastboot.log`。

用户的新照片确认，第 306 页的 VA 为 `0xfffffff023000000`、PA 为 `0xbfbee000`，随后打印 `VM expand` 和 `VM tt page allocation: level=3`，没有出现分配返回。当前路径需要扩展 L3 页表，而 `pmap_pages_alloc_zeroed` 依赖尚未建立的 VM 空闲页链表。

调用关系核对发现：`early_boot_progress_vm_ready` 先用 `ml_io_map_wcomb` 映射帧缓冲，随后 `PE_create_console` 经 `initialize_screen` 再映射一次。13T 的每份映射为 `round_page(0xa50 * 0x1300) = 0xc3f000` 字节（约 12.25 MiB）；`arm_vm_init` 原本只为一份帧缓冲预建 L3 页表。根据数组起点、两份帧缓冲和前两份哈希表的大小，可重建本次动态 VA 起点 `0xfffffff021600000`，原预建范围恰好结束于实测停点 `0xfffffff023000000`。这是源码与屏幕地址一致的根因解释，修复效果仍需真机验证。

新增 `zzzzzzz-early-framebuffer-page-tables.patch`，仅在启用 `XNU_EARLY_BOOT_PROGRESS` 时为第二份帧缓冲预建页表，不改动 VM 分配器或 256 MiB 物理内存窗口。现有源码测试增加一项检查，直接编译补丁中的计算语句，覆盖本次第 306 页边界、四种 2 MiB 地址偏移、诊断开关和空帧缓冲；八项测试通过。全套有序补丁对固定版本 `arm_vm_init.c` 的应用检查通过。第 14 次云端构建及临时启动照片已定位到 AppleImage4 所需设备树节点缺失，修正版待测试。

[第 14 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39846520174)以提交 `55ad302` 成功构建，源码回归、只读存储和 panic 参数检查全部通过。产物位于 `out/oneplus13t/actions/run-14/`；内核为 21,504,448 字节，SHA-256 为 `9c783e1367007e8c738c20d25a5635b414f8f3108b45bb08067dca480edca6f3`。云端/本地哈希、FAT 内嵌内核、模式 10 和详细日志参数核对通过，分池输入仍为 1,266/1,119 条，ADT 与 run-13 仅随机种子不同。

完整镜像为 `out/oneplus13t/boot/stage6-run-14-page-tables/boot.img`（15,216,640 字节），封装与解包验证通过。对用户恢复到 Fastboot 的同一设备执行了 `fastboot boot`，Sending 和 Booting 均返回 OKAY，日志为 `out/oneplus13t/logs/stage6-run-14-page-tables-fastboot.log`。随后用户照片确认内核越过 VM 初始化并进入 BSD/UFS 路径，早期页表修复已获真机验证。

第 14 次照片的 panic 正文为 `UFS ROOT FAILURE: unsupported SMMU geometry`，阶段为 `SMMU planning`，结果 `e00002d8`。实测 `IDR1=0x60000053`、`IDR2=0x5111`；控制器仍为 `CAP=0xd5c7031f`、`VER=0x400`、`HCS=0x10f`、`HCE=1`，DMA 区已分配且连续长度为 `0x22000`。命令计数和块读取计数均为零，尚未发出 SCSI 读取或读取 GPT。

按固定版本 Linux SMMU 驱动中的 IDR1 字段定义，`0x60000053` 表示 4 KiB 寄存器页、128 页全局区域和 83 个 context bank，访问全部 context bank 需要 `0xd3000` 字节；NativeUfs 的旧平台范围为 `0xd0000`，因此在任何 SMMU 配置写入前被边界检查拒绝。原机 `sysinfo/live.dtb` 的 `/soc/apps-smmu@15000000/reg` 为 `0x15000000 0x100000`，与 [Linux SM8750 设备树](https://github.com/torvalds/linux/blob/master/arch/arm64/boot/dts/qcom/sm8750.dtsi)一致。

修复将 SM8750 的映射范围、规划器和只读 context-bank 探测统一为该 1 MiB 区域；旧平台保持原范围。保留地址宽度、页大小、占用、读回和写入顺序检查；SM8750 超过当前完整扫描能力的 stream 数量会明确拒绝，避免只扫描部分条目后占用其他设备的 context bank。现有 SMMU 测试新增实测 IDR1/DMA、最高 context bank、占用回退、映射边界及拒绝后零写入检查。七项 Stage 6 生产路径测试（含采集 GPT）、旧平台 SMMU 测试、八项源码测试和原机资源检查均通过，ASan/UBSan 未报错。

已删除定位 VM 卡点时加入的每页 VA/PA 打印，`startup_debug` 改为 `0`，保留 VM 阶段边界及 panic 页。全套有序补丁应用检查通过；后续启动应减少初始化地址刷屏。第 15 次云端构建及临时启动已完成，后续屏幕结果见下文。

[第 15 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39849922905)以提交 `af3a84e` 成功构建并通过全部检查。产物位于 `out/oneplus13t/actions/run-15/`；内核为 21,504,240 字节，SHA-256 为 `ceaec696563b2345710ce0ce351c6dda33c3c4c894c3ab2bfed5e7bf957d8fb1`。云端/本地哈希和 FAT 内嵌内核一致；实际配置为模式 10、`startup_debug=0`，逐页打印字符串已从最终内核删除，关键阶段日志仍在。分池输入仍为 1,266/1,119 条，ADT 与 run-14 仅随机种子不同。

已生成 `out/oneplus13t/boot/stage6-run-15-smmu/boot.img`（15,216,640 字节），封装与解包验证通过。对同一 Fastboot 设备临时启动，Sending 和 Booting 均返回 OKAY；日志为 `out/oneplus13t/logs/stage6-run-15-smmu-fastboot.log`。随后照片确认新的 panic 为 `unsupported SMMU stream count`，详见下文。

第 15 次新照片的正文从 `unsupported SMMU geometry` 变为 `unsupported SMMU stream count`，源码位置为 `NativeUfs.cpp:1771`。后一个字符串仅存在于新加入的检查中，确认运行的是新内核；几何检查已通过，但尚未配置 context bank 或发送 UFS 命令。当前拒绝来自 `IDR0.NUMSMRG > 128`，原始 IDR0 尚未出现在此 panic 页中。

同版 OnePlus Linux `arm-smmu-qcom.c` 的 `qcom_smmu_cfg_probe` 明确将超过 128 的映射组限制为前 128 个标准组，原因是额外组的寄存器行为不同。上一轮新增的直接拒绝条件比该兼容处理更严格。后续模式 7 已取得原始 IDR0 和现有 stream 状态，修复见下文。

已从 run-15 的原 payload 制作 `out/oneplus13t/boot/stage6-run-15-smmu-registers/boot.img`，只将模式 10 改为模式 7 并更新菜单标题。内核与 ADT 均逐字节一致，配置读回及 boot 封装验证通过。对用户恢复的 Fastboot 设备临时启动，Sending 和 Booting 均返回 OKAY；日志为 `out/oneplus13t/logs/stage6-run-15-smmu-registers-fastboot.log`。模式 7 只读取 SMMU 全局寄存器及标准 stream 条目，不修改 stream 配置。

模式 7 照片显示 `sCR0=002f0406`、`IDR0=4c017e84`、`IDR1=60000053`、`gfsr=0`。原始组数为 132，诊断扫描前 128 组，其中 7 个有效条目均为 TRANSLATE；UFS SID `0x60` 匹配条目 0，`SMR=80000060`、`S2CR=00000000`。这是只读诊断的预期 panic，尚无 UFS 命令或存储块读取结果。

修复恢复高通驱动的 128 组上限，不访问额外四组。对 SM8750，仅允许实测的精确 SID `0x60`、`S2CR=0` 条目从 bank 0 转向空闲的顶部 bank；其他属性、掩码匹配和重复 SID 继续拒绝。接管前仍要求 UFS 队列空闲并停止；先完成新 bank 配置及读回，再修改 UFS 的 S2CR。原 bank 0 及其他 stream 不写入。主机测试使用实测 ID 和 UFS 条目，另用合成的其他 stream/旧 bank 内容验证保留、回退、写入顺序、读回失败和 MMIO 边界；旧平台回归也通过。完整存储回归结果记录在 `out/oneplus13t/logs/stage6-run-16-tests.log`。硬件效果待屏幕日志确认。

[第 16 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39853616767)以 `ccce59f` 构建成功并通过全部检查。产物位于 `out/oneplus13t/actions/run-16/`，实际内核为 21,504,240 字节，云端/本地哈希、FAT 内核和模式 10 参数一致；旧的 stream-count 拒绝字符串已移除。分池输入仍为 1,266/1,119 条，ADT 与 run-15 仅随机种子不同。

完整镜像为 `out/oneplus13t/boot/stage6-run-16-smmu-stream/boot.img`（15,216,640 字节），boot v4、64 MiB 内嵌负载及解包比对通过。已对同一设备执行临时启动，Sending 和 Booting 均返回 OKAY；日志为 `out/oneplus13t/logs/stage6-run-16-smmu-stream-fastboot.log`。随后照片确认的 SMMU 与 UFS 结果见下文。

run-16 照片显示 `UFS ROOT FAILURE: NOP OUT`、`result=e00002d6`、`CMD n=1`、`db=1`、`ocs=0f`、`polls=2`、`dbSeen=1`、`isSeen=0`。SMMU 为 slot 0、`SMR=80000060`、`S2CR=52`（bank 82）、`CBAR=10000`、`SCTLR=0`、`CBA2R=1`，说明规划、配置和读回检查已通过。全局故障为 `0->0`，context-bank 状态为 `400->400`；该值没有变化，不能作为本次新增转换故障的证据。尚未执行 SCSI/GPT 读取。

下一版只补故障证据：保存等待预算与实际经过的绝对计数器 ticks，失败时读取 CNTFRQ/CNTKCTL；对专用 DMA 区域执行 invalidate-only 后读取原始 OCS 与响应头。快照可能仍被控制器修改，不能据此将命令认定为完成，超时后的隔离和禁止重用继续生效。现有测试新增“DMA 已有回复但 doorbell 仍为 1”的故障，确认仍返回超时且不重用缓冲区；八项存储路径测试及诊断文本边界检查通过，最大字段加八项媒体信息为 2,089 字节，低于 2,500 字节容量。日志为 `out/oneplus13t/logs/stage6-run-17-tests.log`。

同版 [XNU rtclock.c](https://github.com/apple-oss-distributions/xnu/blob/d8b80295118ef25ac3a784134bcf95cd8e88109f/osfmk/arm/rtclock.c) 的短延时底层使用 WFE。它是否造成当前轮询间隔异常仍需新增读数确认，本轮未修改计时器、SMMU 路由或 UPIU 描述符。

[第 17 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39856037282)以 `5828caf` 构建成功，全部云端检查通过。产物位于 `out/oneplus13t/actions/run-17/`，内核为 21,520,624 字节；云端/本地哈希、FAT 内嵌内核及实际参数核对通过，新增 WAIT 字符串存在。分池输入仍为 1,266/1,119 条，ADT 与 run-16 仅随机种子不同。

完整镜像 `out/oneplus13t/boot/stage6-run-17-timeout/boot.img` 为 15,216,640 字节，封装解包比对通过，已临时启动；Sending 和 Booting 均返回 OKAY。日志为 `out/oneplus13t/logs/stage6-run-17-timeout-fastboot.log`。随后照片确认 NOP 仍超时，详见下节。

当前未刷写任何手机分区，未启用 Data 持久化或诊断日志落盘。已实测的 run-9 回退镜像仍位于 `out/oneplus13t/boot/xnu-source-run-9-root-panic/boot.img`。

## 恢复检查

在设备仓库执行：

```sh
python3 scripts/test-upstream.py
python3 scripts/test-adt.py
python3 scripts/test-stage6.py --captured sysinfo/stage6-20261022
```

云端没有原机采集文件，使用 `python3 scripts/test-stage6.py --tree "$UNIXNU_TREE" --openssl-prefix "$(brew --prefix openssl@3)"`。构建日志位于 `out/oneplus13t/logs/`。发生额度中断时，从本节及“当前断点与下一步”续接；无需重新分区。


## 第十七次真机结果与轮询、汇编修正

屏幕显示 `WAIT ticks=91411e/3a9802 hz=124f800`：计数器为 19.2 MHz，预算约 200 ms，实际约 495.802 ms，仅两次轮询。失效快照为 `DMA ocs=f rsp=00000000`，doorbell 为 1，未见控制器写回完成。SMMU 配置读回继续通过，global fault 为 0→0，context FSR 为 0x400→0x400；这些结果不能证明 DMA 已经正确到达控制器。

照片中的 `cntkctl=e00002d6` 无效。对 run-17 完整内核反汇编后确认，`mrs CNTFRQ; mrs CNTKCTL` 只生成第一条指令，第二个输出寄存器残留超时错误码。相同的 Apple Mach-O 汇编分号规则还影响 ArmCpu 的计数器读取、SGI 写入和屏障，以及 BootProgress 的中断屏蔽。现统一使用换行分隔；同时修正未启用的 SGI 自测中输入、输出操作数序号写反的问题。

按当前固定 XNU 源码，CPU 注册没有提供 powergate latency 时，`ml_delay_should_spin` 返回 false，`IODelay(2)` 在可等待上下文中会走线程等待路径。SM8750 UFS 的两微秒轮询改为 `mach_absolute_time` 加 deadline 的忙等，保留 200 ms 命令预算及失败隔离；系统其他延时与事件流配置不变。尚不能据此认定 NOP 故障已修复。

`out/oneplus13t/logs/stage6-run-18-tests.log` 记录八项存储路径 ASan/UBSan 测试和真实 GPT 检查通过。新增检查提取生产代码的 21 段多指令汇编，按 ARM64 Mach-O 编译并反汇编，核对每一条系统寄存器指令和屏障；超时故障测试确认轮询不调用线程延时且仍拒绝重用 DMA。隔离准备、源码内核检查和 BootProgress 主机检查亦通过。


## 第十八次构建与临时启动

[第 18 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39858691906)以 `a4fec23` 构建成功，全部云端检查通过。产物位于 `out/oneplus13t/actions/run-18/`，内核为 21,520,624 字节；云端/本地哈希、FAT 内嵌内核和参数检查通过，分池记录仍为 1,266/1,119 条，ADT 与 run-17 仅随机种子不同。最终内核反汇编确认 CNTKCTL 读取、计时器/SGI 屏障、SGI 写入、UFS 忙等循环及 panic 中断屏蔽指令均存在；轮询循环位于独立的 `pollUfsTransfer` 函数中。

`out/oneplus13t/boot/stage6-run-18-poll/boot.img` 为 15,216,640 字节，封装及解包比对通过，已临时启动；Sending 和 Booting 均返回 OKAY。日志为 `out/oneplus13t/logs/stage6-run-18-poll-fastboot.log`。本轮没有写入分区；后续屏幕结果见下节。


## 第十八次真机结果与计划位置

照片显示 `polls=50816`（格式为十进制），`WAIT ticks=3a9830/3a9800 hz=124f800 cntkctl=34f`。按 19.2 MHz 换算，预算 200 ms、实际约 200.0025 ms；短轮询已恢复正常，CNTKCTL 读取也不再残留错误码。首条命令仍为 `NOP OUT` / `e00002d6`，doorbell=1、OCS=0xf、DMA response=0。SMMU 配置读回通过；global fault 为 0→0、context FSR 为 0x400→0x400，没有这次命令新增故障的证据，但仍不能证明 DMA 正常。`IO reads=0`、媒体窗口均为零，GPT/分区字段尚未填充。

按最初 bring-up 顺序，阶段 1–5 的源码探测内核启动链已走通，并进入 BSD 根设备等待；阶段 6 停在底层存储命令通信，还未到 GPT/`unixnu` 识别、OS/SystemOS 发布和根卷挂载。阶段 7 用户态尚未开始。现有 framebuffer 字符输出用于内核诊断，不代表 iPadOS 图形界面或显示服务已经启动。

## 第十八次之后的候选修复：SMMU 同步与队列聚合

补丁补上两处交接处理，已用于下节的第 19 次构建与临时启动。后续屏幕确认仍在 NOP 超时，尚未确定根因。

SM8750 在 SMMU 配置读回通过后执行 `TLBIALLNSNH` 和 `sTLBGSYNC`，最多忙等 100 ms，确认 `sTLBGSTATUS.GSACTIVE` 清零后才启动 UFS 请求队列。写入值使用 `0xffffffff`，沿用 [Linux SMMU 驱动](https://github.com/torvalds/linux/blob/master/drivers/iommu/arm/arm-smmu/arm-smmu.c) 对高通 trapped-MMIO 的非 WZR 处理。该操作失效非安全域的 TLB 缓存，保留 stream 映射与页表；run-19 的 `tlb=0` 确认同步检查通过，但不能证明 DMA 地址路径正确。同步超时会在发送 NOP 前停止，错误为 `SMMU TLB sync timeout`。

队列启动前关闭固件遗留的 `UTRIACR` 中断聚合并读回检查，UTRD 设置 Interrupt Command 位，保持 HC 的 `IE=0` 和现有轮询完成条件。Linux 的设备管理命令及 EDK2 的 NOP 均设置该位。此前没有记录聚合寄存器，因此这属于候选修复，尚无证据证明聚合导致了 run-18 的卡住。

新 panic 行为 `PATH ie=... iacr=旧值->当前值 memcfg=... tlb=...`。到达 NOP 时预期 `ie=0`、`iacr` bit31 清零、`memcfg` bit0 清零、`tlb` bit0 清零；`tlb=ffffffff` 表示尚未采样。此处更正原先的位号：`MEM_CFG` bit0 选择 MCQ，bit1 用于 ESI 中断。即使这些条件全部满足，也只说明配置与同步检查通过，仍需 `doorbell` 清零及 OCS/UPIU 完成响应才能证明通信成功。若 NOP 仍超时，结合这一行继续区分队列配置与 DMA 路径；保留原来的 DMA 隔离，禁止超时后复用或重试。

本地已通过八项 Stage 6 ASan/UBSan 测试、21 段生产 ARM64 汇编的 Mach-O 检查、补丁隔离准备测试、旧平台的命令与 SMMU 回归，以及最大宽度诊断文本检查。新增用例覆盖同步立即完成、延迟完成、持续忙超时、聚合关闭失败和请求标志。run-18 镜像保持原样。

## 第十九次构建与临时启动

用户授权后，将仅包含本次 UFS 补丁的提交 `8912bfc` 推送至现有 `bringup/stage6-unixnu` 分支。[第 19 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39861947626)已成功完成源码准备、存储回归、完整 XNU/FAT 构建及 panic 参数检查。产物位于 `out/oneplus13t/actions/run-19/`，内核为 21,520,624 字节。云端报告与本地哈希、FAT 内嵌内核逐字节比对和只读模式 10 参数检查通过；ADT 与 run-18 仅随机种子不同。

最终 Mach-O 反汇编确认 SMMU 的 `TLBIALLNSNH`/`sTLBGSYNC` 使用非 WZR 寄存器写入，保留屏障、状态读取和限时轮询；队列聚合关闭操作和 UTRD Interrupt Command 位也已进入最终内核。

完整镜像为 `out/oneplus13t/boot/stage6-run-19-dma-sync/boot.img`（15,220,736 字节）。沿用 run-18 的 UEFI 和原机 DTB，boot v4、64 MiB 内嵌负载及封装解包比对通过，Windows 读取的镜像哈希与本地一致。已对连接的 Fastboot 手机执行临时启动，Sending 和 Booting 均返回 OKAY；日志为 `out/oneplus13t/logs/stage6-run-19-dma-sync-fastboot.log`。未刷写分区。

后续手机照片确认第 19 次构建仍停在 `NOP OUT`：`db=1`、`ocs=0f`、`rsp=0`、`is=0`，未进入 SCSI 或 GPT 读取。新增信息为 `PATH ie=0 iacr=0->0 memcfg=0 tlb=0`：固件原本未开启中断聚合，TLB 同步检查也已通过，本次修改未恢复请求完成。`hcs=10f`、`hce=1`、`rsr=1` 和无新增 SMMU fault 仍不足以证明设备收到 NOP。

## run-19 后的链路状态检查候选

现有接管流程直接启动队列并发送 NOP，没有读取物理链路状态；之后的 SCSI 设备唤醒无法帮助一个尚不能完成 NOP 的链路。当前照片没有 TX 状态，因此固件留下 Hibern8 只是待验证假设。

SM8750 的队列启动前现在读取本地 `MPHY_TX_FSM_STATE`（属性 `0x0041`，TX lane 0），仅当值为 `1` 时发送 `DME_HIBER_EXIT`。实现对照本地 SM8750 OEM 内核的 `ufs_qcom_check_hibern8()`、`ufshcd_uic_pwr_ctrl()` 和 UFSHCI 定义：发送前清除旧完成位，退出时同时等待 `UCCS` 与 `UHXS`，检查 UIC 返回码和 `UPMCRS=PWR_LOCAL`，再读 TX 状态。自动休眠计时器若启用则关闭并读回确认，避免查询后再次休眠。普通寄存器及 UIC 命令完成等待上限为 100 ms，Hibern8 退出事件另等最多 500 ms；SM8750 使用计时器忙等，避免早期 `IODelay` 依赖调度唤醒。

新增 `LINK tx=前值->后值 cmd=命令 rc=返回码 is=完成状态 ahitBefore=原值`，未取得的 TX 状态或返回码用 `ffffffff` 表示。读状态或退出失败会在请求队列启动、发送 NOP 之前停止；未加入链路复位、冷启动或超时后 DMA 重试。另将 MCQ 拒绝条件从 `MEM_CFG` bit1 修正为 bit0；run-19 中该寄存器为零，所以位号错误解释不了这次超时。

本地补丁准备、八项 Stage 6 ASan/UBSan 测试（含已采集 GPT）、21 段 ARM64 汇编检查、旧平台命令回归及最大诊断长度检查通过。新增故障注入覆盖已唤醒链路、Hibern8 退出、旧完成位、UIC 未就绪/超时/错误返回、致命错误、缺少退出事件、错误电源状态、退出后仍在休眠及自动休眠关闭失败。候选后续已通过第 20 次完整 XNU 构建及 GPT/首块真机读取。成功检查页未打印 TX 前后状态，尚不能仅凭这页确定实际执行了 Hibern8 退出分支。


## 社区实现对照（2026-10-23）

按用户提供的[社区设备列表](https://unixnu.com/zh/devices/)查询，并检查公开代码。下表中的实机进度来自维护者记录；本项目未独立复测这些设备。

| 设备 / 已检查版本 | 相关证据 | 对当前问题的意义 |
| --- | --- | --- |
| 小米 17 Pro / SM8850，`ios-pandora` `d338ef09c93b` | [实机记录](https://github.com/ShueiTsuki/ios-pandora/blob/d338ef09c93ba7e69d03e997478fe3ad3acda309/device/DT_FINDINGS.md)记录 `CAP=d5c7031f`、`VER=400`、`HCS=10f`、`MEM_CFG=0`，Hibern8 中 `DBR=1`、`IS=0`；退出后 TX/RX 变为 5，并收到 SCSI 响应 | 与 run-19 的控制器和超时表现最接近，支持优先验证链路休眠假设 |
| 一加 10 Pro / SM8450，`UniXNU-negroni` `f812002ae3e6` | [0092 补丁](https://github.com/pawlickerr/UniXNU-negroni/blob/f812002ae3e6b861d23007efdfd9f1c394934ba9/patches/xnu/0092-negroni-ufs-wlun-active.patch)修正设备管理 WLUN `0xd0` 上的 ACTIVE 命令；设备页报告 SpringBoard | 属于 SCSI 已能返回后的设备电源问题；我们已有相同 WLUN/ACTIVE 命令，不能用它解释 NOP 不完成 |
| 一加 Ace 5 / SM8650，`UniXNU-OnePlus-Ace5` `694b39eb76e4` | [设备页](https://unixnu.com/zh/devices/giulia)报告 Hello/Setup；[读取探针的 SMMU 接管](https://github.com/tycykp/UniXNU-OnePlus-Ace5/blob/694b39eb76e4019c75c89780812c68c12070658e/scripts/ufs-read/GiuliaSmmuTakeover.h)可把精确 SID 改路由到空闲 context，保留旧 context | 该代码处理原 context 不适合接管的情况。不能据此认定它解决了与 run-19 相同的故障；本轮不增加 SMMU 改路由 |
| 小米平板 7 / SM7675，`UniXNU-uke` `0fde2b1b53b8` | [进度记录](https://github.com/Allenwdk/UniXNU-uke/blob/0fde2b1b53b871e9b33b1b242a7034f56e2c71c4/docs/PROGRESS.md)报告 GPT、根挂载和 launchd；RootCommands/RootQueue/SmmuTakeover 与我们固定的上游基线文件相同 | 主要差异在板级时钟、根卷发布和用户态；未找到对应 NOP 超时的额外修复 |
| 小米平板 8 Pro、一加平板 2 Pro等 SM8750 条目 | 列表和设备页分别记录 CI 编译或 XNU 入口阶段，未报告原生 UFS 根成功 | 暂未找到同 SoC、已验证能直接套用的存储接管方案 |

`UniXNU/NativeUfs` 查询时的 HEAD 仍为本项目固定的 `af785c1777161a62931425c2faaa536ce0bebd5b`，没有发现新的上游提交可直接更新。列表中的 `jasper2863/UniXNU-giulia` API 返回 404，改查同页列出的 tycykp 仓库。

Pandora 的[0118 补丁](https://github.com/ShueiTsuki/ios-pandora/blob/d338ef09c93ba7e69d03e997478fe3ad3acda309/xnu/patches/0118-pandora-ufs-hibern8-exit.patch)先等 UCCS（100 ms），再等 UHXS（500 ms），检查 `UPMCRS=PWR_LOCAL`。本轮沿用已有条件退出实现，并据此将两个等待分开；增加 250 ms 延迟退出成功及 500 ms 无退出事件失败测试。保留仅在 TX 状态确认为 1 时执行退出、错误时阻止 DMA 队列启动的约束。社区证据增强了假设，但不代替本机测试。

用户已授权后续 GitHub Actions 构建，并明确手机断开、真机测试留待回来后进行。本轮只准备下一次临时启动镜像。


## 第二十次构建与后续实机结果

仅包含 UFS 补丁的提交 `df66c896446f1870d44e0839841701eeb10a4050` 已推送到现有 `bringup/stage6-unixnu` 分支。[第 20 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39864645069)全部成功，包含源码准备、板级检查、存储回归、完整 XNU/FAT 构建和 panic 参数检查。产物下载至 `out/oneplus13t/actions/run-20/`。

内核 `kernel/kernel.macho` 为 21,520,800 字节，SHA-256 为 `c03805398ca83f376b39ef136d75d122b37b1bc0298937b7993a5ac213d267db`。本地哈希与云端报告一致，FAT 内嵌内核逐字节相同；启动参数仍为 `native-ufs-probe=10 native-ufs-diagnostics=1 startup_debug=0`，ADT 与 run-19 仅随机种子不同。最终 Mach-O 反汇编确认 `DME_GET 0x0041`、TX=1 条件判断、`DME_HIBER_EXIT 0x18`、UCCS/UHXS 分段等待及 `UPMCRS` 检查均已进入内核。

待测镜像为 `out/oneplus13t/boot/stage6-run-20-hibern8/boot.img`，15,220,736 字节，SHA-256 为 `409987aecee5058d5fdf7fcc975b17c7435493b52727626f848fe3a98b2b7460`。boot v4、64 MiB 内嵌负载和封装解包比对通过；UEFI、原机 DTB 与 run-19 相同。`boot.json` 保持 `hardware_tested=false`。用户已拔掉手机，本轮没有调用 Fastboot，也没有刷写分区。

下次回到 Fastboot 后，使用此镜像临时启动。若出现 panic，优先记录新的 `LINK` 行与原 `CMD/QUEUE/PATH` 行：`tx=1->5` 表示采样到 Hibern8 并退出至 HS burst；若随后仍为 NOP 超时，则继续检查 DMA 路径。`tx=5->5` 表示查询时链路已在 HS burst，本次未执行退出。`cmd=18` 且失败时结合 `rc`、`is` 和 `hcs` 判断命令、退出事件或电源结果，不能仅凭某个状态值认定存储已恢复。是否真正读取 GPT 仍以完成响应和后续读取阶段为准。


### 第 20 次候选的只读检查通过

用户后续提供的照片显示 `NATIVE_UFS root check`，触发点为 `NativeUfs.cpp:1847`。对照该构建源码，这是模式 10 在 `hostBringUp()` 与 `findRootLayout()` 成功之后主动执行的诊断 panic。它表明 NOP、后续设备命令、LUN 容量读取、GPT 及分区首块读取均已通过本次检查；没有走之前的 `UFS ROOT FAILURE: NOP OUT` 分支。

照片中的 `partition=unixnu first=2ad8f00 last=3ad8eff` 对应十进制 LBA 44,928,768 至 61,705,983，共 16,777,216 个 4096 字节块，即 64 GiB，与板级配置及 Android 采集一致。LUN 0 末 LBA 为 `3ad8fff`；LUN 1–5 的末 LBA 分别为 `7ff`、`7ff`、`bff`、`9afff`、`1fbff`，六个 LUN 块大小均为 4096。

`block0 magic 00000000 00000000`、`ext4magic=0000`、`ext4blocks=0` 表示打印出的头部字段为零，不能据此断言整个分区全零。`manifest status=1 windows=0` 的源码含义是未找到 `SHNGROOT` 标识，符合本流程尚未部署根镜像的状态。当前内核带 `NATIVE_UFS_PROBE_ONLY=1`，完成上述探测后不会发布 IOMedia 根卷；页面下方的根设备等待阶段与此一致。

本轮据照片和同版源码确认结果，仅更新文档，没有修改驱动、重新构建或操作手机。后续进入根镜像部署和完整根卷内核集成阶段；持续读取稳定性、APFS 挂载与用户态仍未验证。


## 根镜像部署与模式 11 准备

2026-10-23，用户授权开始部署并将设备连接到 Fastboot。现场确认序列号 `3B15BB01BAT00000`、产品 `sun`、槽位 B，`partition-size:unixnu=0x1000000000`，分区类型为 raw。写入前重新计算本地镜像完整 SHA-256，与 `unixnu-root.json` 的 `fd43ee7035ce185ce4215ac93fdc006fd784a54b3b7442e21457c226cbe03093` 一致。部署使用项目指定的 Windows platform-tools，目标限定为 `unixnu`，`-S 256M` 分块；完成结果另记于下文。

模式 11 镜像位于 `out/oneplus13t/boot/stage6-run-20-root-windows/boot.img`，复用第 20 次已通过 UFS/GPT 实测的内核，只将 FAT 配置切换为 `native-ufs-probe=11` 并修改菜单标题。配置读回一致，boot 封装与解包比对通过。该模式读取 manifest 及每个窗口的首块后主动 panic，不执行根卷发布或挂载，也不校验手机上全部 8.74 GiB 数据。

本地镜像对应的模式 11 预期字段：

| 字段 | OS（w0） | SystemOS（w1） |
| --- | --- | --- |
| offset（十六进制） | `100000` | `16a600000` |
| size（十六进制） | `16a408600` | `c4e00000` |
| GPT 显示字段 | `20494645 54524150` | `00000000 00000000` |
| manifest 中 SHA-256 前四字 | `e5634d04 a8ac35f0 24845f58 3394e0a3` | `b4908cde 41d23e6b c05e6af5 1a2c9eeb` |

应同时出现 `manifest status=0 windows=2`、两个窗口的 `read=1`。SystemOS 是原始 APFS，首块偏移 32 为 `NXSB`，没有外层 GPT；模式 11 打印的两个 GPT 字段为零符合本地输入，不应单凭这两个零判定读取失败。屏幕中的 SHA 来自 manifest，不能代替窗口数据的完整读回哈希。

同时完成了根卷内核的本地预链接准备：使用第 20 次原生内核、固定的 `21H461` KernelCache 和现有 NativePrelink 工具，分别生成 `out/oneplus13t/kernel/storage-prelink-check.macho`（54,071,296 字节）与 `root-prelink-check.macho`（54,366,208 字节）。后者采用固定参考配置的 30 个组件闭包；预链接保留 Apple 可执行字节，原始输入未修改。现有 AMFI/PMGR 静态检查通过，确认本版 AMFI 的 provider 调用与原始 ApplePMGR/AppleT8011PMGR 方法匹配。这些是构建准备产物，报告仍明确标记 `abi_qualified=false`、`loadable=false`、`runtime_qualified=false`；未将它们封装启动。NativeUfs 完整存储类绑定、签名策略入核、平台 provider 发布、根卷配置及内存容量验证仍待完成，不能用本次静态检查代替真机挂载验收。


部署结果：`out/oneplus13t/logs/stage6-root-flash-unixnu.log` 记录 34/34 个 sparse 分块的 Sending/Writing 全部 OKAY，进程退出码为 0，Fastboot 报告总用时 611.509 秒。镜像预处理从 WSL UNC 路径读取原始文件，期间没有传输输出；后续已正常开始分块发送并完成。仅写入 `unixnu`，未执行其他分区的 flash/erase。此结果确认 Fastboot 写入完成；手机侧全镜像读回校验尚未进行。

模式 11 已对同一设备执行临时 `fastboot boot`，Sending 和 Booting 均返回 OKAY，退出码为 0，总用时 0.835 秒；日志为 `out/oneplus13t/logs/stage6-run-20-root-windows-fastboot.log`。随后用户提供的屏幕结果确认 manifest 与两个窗口首块读取通过，详见下文。


模式 11 真机照片确认：`NATIVE_UFS root windows`，`partition=unixnu first=2ad8f00 last=3ad8eff manifest status=0 windows=2`；OS 的 `off=100000 size=16a408600 gpt=20494645 54524150 read=1`，SystemOS 的 `off=16a600000 size=c4e00000 gpt=00000000 00000000 read=1`。两行 SHA 前四字也与上表一致。停点 `NativeUfs.cpp:1880` 是该模式输出结果后的主动 panic，页面同时显示此前没有记录 fatal exception。由此确认已写入镜像的 manifest、窗口布局及两个窗口首块可由 XNU 原生 UFS 路径读出；未据此声称窗口全量哈希验证、APFS 挂载或用户态启动成功。


## 模式 12 候选集成

模式 11 通过后，候选配置开启完整 NativeUfs 块设备类和已有签名策略验证路径，预链接固定 `21H461` 的 IOStorageFamily/APFS 依赖闭包。默认参数为 `native-ufs-probe=12`，由原有报告线程显示 IOMedia 发现结果；仍编译 `NATIVE_UFS_READ_ONLY=1`，未启用根卷挂载或用户态启动配置。模式 10/11 的已实测镜像保留在 `out/`，可继续作为底层读路径基线。

`build-ufs-storage-bindings.py` 改编自 uke 固定提交的绑定检查，通过原始 KernelCache 核对公开 IOBlockStorageDevice 的 190 槽方法表、176 个继承方法、构造器、元类及基类析构语义，随后应用固定预链接偏移；不依赖另一个设备未公开的运行记录。脚本遇到版本、方法表或导入不匹配会停止构建。macOS 实际编译与绑定结果尚待云端确认。

`prepare-ufs-policies.py` 复用 VerifiedRoot 的实际 C/RSA/篡改拒绝测试，从固定 OS/SystemOS 镜像生成两份策略，并用 C 校验器重新验证每一块。云端生成的私钥仅留在临时构建环境，不纳入上传路径；新内核的公开信任锚可与此前本地策略不同，但两份原始窗口的完整哈希固定，手机上的根镜像无需因此重刷。

完整策略约 70 MiB，驱动还会建立受保护副本。因此候选将 DarwinBoot 请求的连续内存从 256 MiB 调至 512 MiB，FAT 负载容量调至 160 MiB。保留加载器实际内存分配及范围检查；新增 ADT 用例检查 512 MiB 请求，原有 256 MiB 输入仍支持。这个新内存窗口尚未进行真机测试。

第 21 次 Actions 已由提交 `323c5f74f055c0b942ce36ca991ce501a34bad07` 启动：<https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39929267713>。本地四项 ADT 检查、源码隔离测试、八项存储回归及 21 段 ARM64 汇编检查通过；云端源码/板级与只读存储检查也已通过，正在准备固定镜像的策略。用户已将手机恢复 Fastboot，候选尚未临时启动。

第 21 次构建随后在存储 ABI 参考对象的编译选项处失败：Apple Clang 不支持 `-Wno-unnecessary-virtual-specifier`，被 `-Werror` 拒绝。此前 NativeAES、完整 NativeUfs 均已编译通过；云端实际完成七组 VerifiedRoot 测试，并逐块验证 OS 的 1,483,785 块和 SystemOS 的 806,400 块。日志保存于 `out/oneplus13t/actions/run-21/logs/`，这些结果不代表手机上的逐块校验已通过。

提交 `c745fdebf599c903ec0feea964cef564e315c984` 仅删除上述无效编译选项，保留严格告警和全部 ABI 检查。第 22 次构建已启动：<https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39931711046>。手机只读查询的 `max-download-size` 为 805,306,368 字节，候选尚未临时启动。

第 22 次构建通过参考对象编译、190 槽位/176 内核方法匹配和构造入口识别，随后被新增的析构入口检查拒绝。固定 kernelcache 中，该抽象类的 D1/D0 为 `brk #1`，D2 位于 `0xfffffff00596edb8`，经导入桩跳转至 `IOService::D2`（`0xfffffff0077c799c`）；先前假定 D1 也为尾跳转不成立。提交 `bfc24028969d19e0795698dce1c658c924704e7c` 按实际指令检查 D1/D0、D2 分支、导入桩及目标符号。本地执行同一检查通过，把目标改为 D0 的负例被拒绝。第 23 次构建：<https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39933152338>，尚待完成及真机验证。

第 23 次构建的全部 11 个 NativeUfs 绑定通过，随后签名策略编译被 XNU 记录中的可选 `EXPORT_HDRS/libsa` 缺失目录告警阻止。提交 `489b4b5970474dcda2389d355a169ac6245f5ad2` 仅增加 `-Wno-error=missing-include-dirs`，该告警仍可见，其余 `-Werror` 保留。本地检查确认真实头文件缺失和普通代码告警仍被拒绝；隔离补丁测试与脚本语法检查通过。

## 第 24 次构建与模式 12 临时启动

[第 24 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39935525749)全部通过，对应提交 `489b4b5970474dcda2389d355a169ac6245f5ad2`。产物位于 `out/oneplus13t/actions/run-24/`，内核为 127,119,360 字节，FAT 负载为 160 MiB。内核与负载的本地哈希匹配云端报告，FAT 内核、ADT 和启动参数读回一致。最终 Mach-O 中两份策略的 UUID、大小和完整镜像哈希均与已部署窗口一致，策略数为 2。

最终内核含 13 个 Mach-O 映像，类型记录为 1,733 项，其中 1,523 项参与分池。按同版 XNU 分配函数重放，`kt_fixed_zones=240` 最大槽位为 26，ASan/UBSan 通过。实际 FAT 中的 ADT 请求 512 MiB，物理基址仍由 DarwinBoot 分配；新内存窗口能否在手机上正常使用仍需屏幕结果确认。

启动镜像为 `out/oneplus13t/boot/stage6-run-24-verified-media/boot.img`，85,360,640 字节。v4 封装与解包比对通过，内嵌 160 MiB 负载，UEFI 和 DTB 与已验证的第 20 次镜像相同。再次确认设备序列号 `3B15BB01BAT00000`、产品 `sun` 后执行临时 `fastboot boot`，Sending、Booting 均返回 OKAY，退出码为 0，总用时 2.655 秒；日志为 `out/oneplus13t/logs/stage6-run-24-verified-media-fastboot.log`。本次未再刷写分区。

模式 12 尝试发布两个经过策略验证的只读块设备，等待最多约 20 秒后主动 panic，显示 `published`、`reads`、`failures`、`media` 及磁盘信息。后续照片显示程序尚未到达该报告线程，而是在 AppleImage4 初始化中停止，详见下节。


## 第 24 次真机结果：AppleImage4 缺少设备树节点

照片显示 `last stage: mac_policy_initmach`、`root: not entered`，实际错误为 `panic: failed to get manifest properties`。这里 MAC 是 Mandatory Access Control（强制访问控制），该阶段属于 XNU 的安全策略初始化，与系统是否为 macOS 无关。

照片中的 caller `0xfffffff004a982d4` 位于第 24 次预链接的 `com.apple.security.AppleImage4`。实际二进制在 `0xfffffff004a98604` 准备字符串 `/chosen/manifest-properties`，于 `0xfffffff004a98618` 调用节点查找，并在 `0xfffffff004a98620` 检查空指针；失败时跳到 `0xfffffff004a98700`，传入照片中对应的 panic 文本。当前 FAT 中的 ADT 确实缺少该节点。这里的属性容器与 `unixnu` 根镜像中的 `SHNGROOT` manifest 是不同对象，不能据此判断已写入根镜像损坏。

已在 `make-oneplus13t-adt.py` 的 `/chosen` 下补上空 `manifest-properties` 子节点，并为 256/512 MiB 两种 ADT 加入节点检查。四项 ADT 测试通过。重新生成时沿用第 24 次随机种子；实际解码比较确认仅新增这个空节点，其余节点及属性、FAT 内核、签名策略和启动参数均保留。没有填入伪造的 manifest 值或修改 Image4 校验代码。

修正版为 `out/oneplus13t/boot/stage6-run-24-manifest-node/boot.img`，85,360,640 字节；UEFI、原机 DTB、v4 封装及内嵌 160 MiB 负载保持一致，封装读回检查通过。该版本尚未临时启动，需要手机返回 Fastboot 后验证；补齐节点仅针对本次已定位的空指针失败，不代表后续 Image4 或根卷检查已通过。


## 后续真机结果：Image4 哈希算法属性缺失

用户新照片显示同一 AppleImage4 panic 调用入口 `0xfffffff004a982d4`，错误变为 `panic: non-sensical crypto hash method:`，`root: not entered`。启动路径已经越过先前缺少 manifest 容器的检查，但仍未到达根卷探测。

同一恢复包的 `out/ipsw/21H461/DeviceTree.j120ap.im4p` 经 IM4P 提取和本地 LZFSE 解压，完整解析 249 个节点；原始 `/chosen/crypto-hash-method` 为 `sha2-384\0`。实际第 24 次 AppleImage4 二进制在 `0xfffffff004a98fec` 引用 `crypto-hash-method`，在 `0xfffffff004a99018` 引用 `sha2-384`，错误文本引用位于 `0xfffffff004a99100`。上一版 13T ADT 没有这一属性。该声明用于 Image4 算法选择，与 VerifiedRoot 策略内部的 SHA-256 是不同用途。

已在 `/chosen` 增加 `crypto-hash-method = "sha2-384"`，保留结尾空字节，并在 256/512 MiB ADT 测试中检查准确值。四项 ADT 测试通过。实际负载比较确认相对上一版只新增这一属性，既有空 manifest 节点、随机种子、其他 ADT 属性、内核、签名策略及启动参数均保持一致。

新镜像：`out/oneplus13t/boot/stage6-run-24-image4-hash/boot.img`。boot 封装和解包比对通过，UEFI、原机 DTB 及 160 MiB 内嵌负载容量保持一致。本轮未对手机执行命令、未刷写分区；修正版尚待临时启动，后续 Image4、卷发现和根卷挂载仍未确认。


## 模式 12 真机结果：APFS 卷发现通过

补齐 `crypto-hash-method` 后，用户照片显示 `NATIVE_UFS media report: published=2 reads=142 failures=0 media=7`，位置为 `NativeUfs.cpp:1784`。该行对应 `mediaReportThread()` 的主动 `panic("%s", gMediaReport)`，用于保存媒体枚举结果。照片还显示此前未记录 fatal exception；本次停机符合模式 12 的设计。

| 媒体 | 照片中的 UUID | 对应内容 |
| --- | --- | --- |
| `disk1s1` | `8846FE78-2910-4297-AF97-D59BB6F8FC16` | SystemOS 卷 |
| `disk3s1` | `04769D26-2CA0-4825-B443-E2E5F88300F2` | OS 根卷 |

两者均与本地只读解析结果及嵌入签名策略一致。`reads=142` 是驱动读取计数，不能据此宣称手机已验证整个 8.74 GiB 镜像。实际已证明两份窗口能发布、原始 IOStorageFamily/APFS 能识别其卷，相关读取没有报告失败。

最后阶段为 `root device wait begin`，最近阶段含 `root fallback: IOMedia Content=Apple_HFS`。当前 ADT 缺少 `/chosen/root-matching`，XNU 使用默认 HFS 匹配，因此没有选中已经发现的 APFS 根卷。

已复用上游的 IOMedia UUID 匹配格式，为 13T ADT 工具增加现有 payload 接口使用的 `--root-match-volume-uuid` 参数；`board.toml` 指向上述 OS 卷 UUID。UUID 先由标准库校验和规范化，再构造匹配字典。六项 ADT 测试通过，包含默认不匹配、有效 UUID 规范化及无效输入拒绝；实际 CLI 输出与负载中的匹配字典一致。

新候选位于 `out/oneplus13t/boot/stage6-run-24-root-match/boot.img`。与上一版逐项比较，仅新增根卷匹配属性，随机种子、其他 ADT 属性、内核、签名策略和启动参数一致。继续使用 `native-ufs-probe=12` 与原有只读构建；没有启用 owner root 信任、改变认证判定或补入用户态安全组件。该候选用于观察根设备选择和挂载进度，不能作为完整用户态启动镜像。报告线程仍可能在挂载完成前主动停止。

封装及解包比对通过，UEFI、原机 DTB 与 160 MiB 内嵌负载容量保持一致。本轮未对手机执行命令、未刷写分区；新候选尚待临时启动。


## UUID 匹配后的真机结果：根卷已挂载，认证未通过

最新照片明确显示 `root device wait returned: matched`、`root device selected: disk3s1`、`setconf returned: disk3s1`，以及 `vfs_mountroot mounted; authentication pending`。随后的 `rootvp not authenticated after mounting @bsd_init.c:1101` 位于根卷认证失败分支；此前没有 fatal exception。这轮已验证 APFS 根卷选择和挂载，尚未通过认证或执行用户态。

当前构建已用 VerifiedRoot 对 UFS 窗口读取做签名策略及逐块校验，但 `CONFIG_XNU_OWNER_ROOT_AUDIT` 和 `CONFIG_XNU_OWNER_ROOT_TRUST` 均未启用，挂载后没有查询这条验证链。不能通过修改启动参数或去掉 panic 来代替挂载设备的认证绑定。

本地提交 `2b010bb` 启用已有的 owner root 审计，继续关闭 owner root 接受开关。它复用 `NativeVirtioBlock` 中已有的挂载设备查询函数：用 BSD 主次设备号匹配唯一 IOMedia，沿 provider 链调用 `native_ufs_block_authenticates()`，将实际卷 UUID 与已验证的 UFS 策略绑定。复用的组件编入内核，但未添加 VirtIO 设备节点；13T 的存储仍由 NativeUfs 提供。构建器要求该组件的原始 IOBlockStorageDevice 导入全部落在已核实的 UFS 绑定集合中。

新增 `native-root-audit=1` 仅在审计检查点输出 `NATIVE_ROOT binding: apple=... owner=... readonly=... mounted=... selected=...` 并主动停机。预计下一步应验证 `owner=1`、`readonly=1` 且两项设备号一致；这些值尚未在真机取得。报告之后的根卷接受、SystemOS/Data 挂载和用户态安全组件集成仍待完成。

本地六项 ADT 测试、两项准备/隔离测试和实际审计检查点的 ASan/UBSan 测试通过，覆盖未启用报告、启用报告、成功/失败绑定值的保留。完整 Apple 工具链编译仍需云端运行。平台自动审批两次拒绝向既有 `IssacL04/UniXNU-Pagani_SM8750` 的 `bringup/stage6-unixnu` 分支推送，补充本会话此前的持续云端构建授权后仍被拒绝，理由是未认可该目的地的明确发布授权。本次没有触发云端构建，没有新的 boot.img，也没有对手机执行命令或刷写分区。


用户随后明确允许该提交推送和构建。`2b010bb7b5bc8bbd03a7c139a99742a0f10809ea` 已推送到既有分支，[第 25 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39947153821) 已启动。构建完成后检查实际内核、负载与启动封装，再进行真机审计。

第 25 次构建在新增测试读取源码目录时失败：同一步骤中 `$UNIXNU_TREE` 尚未从 `$GITHUB_ENV` 生效。提交 `80b5729` 仅改为使用已有 `$TREE`。第 26 次构建（run `39947395002`）已通过该测试、ADT 和只读存储检查，正在继续完整构建。


## 第 26 次构建：根卷绑定审计镜像已准备

[第 26 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39947395002) 已全部成功，提交为 `80b57292a1a4e99731d14a9f53ff066d006d1e20`。新增检查点测试、只读 UFS 测试、原始存储绑定、完整 XNU 编译及 panic 参数路径检查均通过。策略构建使用实际 RSA 与 C 校验器验证 OS 的 1,483,785 个块和 SystemOS 的 806,400 个块。新增认证查询组件编译成功，其全部 IOBlockStorageDevice 导入均在已核实的 NativeUfs 绑定集合内。

下载产物位于 `out/oneplus13t/actions/run-26/`。最终内核与 FAT 内嵌内核完全一致，实际 ADT 包含 OS 卷 UUID、两个已修复的 Image4 输入和 512 MiB DarwinBoot 分配请求；`native-root-audit=1`、模式 12 和原有只读配置均正确。实际内核包含挂载设备查询、UFS 验证回调及诊断文本，嵌入策略数量为 2；`native_owner_root_trust_enabled` 位于零填充的 `__common`，owner root 接受保持关闭。对实际预链接内核的分配记录重放通过：13 个映像、1,734 条类型记录、1,524 条参与分池，预算 240 时最大 26 槽，ASan/UBSan 无报错。

启动镜像为 `out/oneplus13t/boot/stage6-run-26-root-audit/boot.img`，85,368,832 字节。封装、解包比对及哈希核对通过，UEFI、原机 DTB、v4 头与 160 MiB 内嵌负载容量保持一致。本轮尚未执行手机启动或分区写入；等待手机返回 Fastboot，或由用户手动临时启动。下一张照片需要核对 `NATIVE_ROOT binding` 中的 `owner`、`readonly` 和两个设备号。

用户确认返回 Fastboot 后，读取到同一序列号 `3B15BB01BAT00000`、产品 `sun`，随后临时启动第 26 次审计镜像。Sending 和 Booting 均为 OKAY，命令退出码 0，总用时 2.566 秒；日志为 `out/oneplus13t/logs/stage6-run-26-root-audit-fastboot.log`。未刷写分区。Fastboot 结果仅确认镜像传输和启动请求成功，认证绑定结果仍需屏幕照片。


## 第 26 次真机审计通过，继续原始 AMFI 启动集成

用户最新照片显示 `NATIVE_ROOT binding: apple=80 owner=1 readonly=1 mounted=1000006 selected=1000006 @bsd_init.c:1264`。`apple=80` 是原生根卷认证的返回值；`owner=1` 来自挂载设备、实际 IOMedia UUID 与已验证 UFS 策略的查询，且根卷只读。后两项按 `%x` 输出，均为 `0x01000006`。检查点按本次构建配置主动 panic；这已完成绑定审计，不代表 launchd 已运行。

提交 `abb7bc7` 启用已有 owner root 接受逻辑：原生认证失败时，仅在上述 owner 绑定查询通过且根卷只读的条件下继续。它同时加入原始 AppleMobileFileIntegrity、CoreTrust、sandbox、ApplePMGR 与文件压缩 kext 的依赖闭包，使用原项目固定的 AMFI 早期初始化入口。设备树保留 13T 身份，新增 DarwinBoot 所需的 TrustCache 内存绑定占位和平台代码限制。

信任缓存由同一 21H461 恢复包的两份未修改原始模块组成，共 61,356 字节，固定 SHA-256 为 `7416ca4f8377146626bb284e2133c76bee6cb4e3ee0af5d648b186235a7323a7`；未加入自签名用户程序。原始 16 KiB 代码签名到 4 KiB 页的验证缓存、SystemOS 挂载/启动、启动 manifest 和 SystemOS union 使用既有实现。本轮不加入可写 Data 分区或持久化功能。

平台 provider 沿用原项目受限 PMGR 实现，保留上游 ABI 名称。构建改为直接核对固定原始 kernelcache，不依赖旧设备的历史构建产物：原始 AMFI 的读/置位/写调用、PMGR 的两个 AON 方法、实际目标 AppleT8011PMGR 的相同常量读/空写指令均通过本地核对。其余未实现的电源操作主动 panic；没有访问 Apple 寄存器或宣称 SM8750 电源管理已经完成。实际 340 槽 C++ 分派与链接仍由云端编译检查。

七项 ADT 测试、真实根卷审计函数测试及信任缓存校验通过；信任缓存的截断、顺序交换和内容损坏输入均被拒绝。提交已推送，第 27 次 Actions 为 https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39960099028 。目前尚无新启动镜像，也未执行本轮手机命令。

第 27 次构建通过了策略、原始信任缓存和原始 PMGR 指令检查，随后在 PMGR 组件编译时因 Xcode 16.4 不认识 `-Wno-unnecessary-virtual-specifier` 而失败。提交 `cd618a2` 仅删除该警告选项，保留 `-Wall -Wextra -Werror` 和全部 ABI 检查，已推送并触发下一次构建。失败日志保存在 `out/oneplus13t/actions/run-27/logs/`。


## 第 28 次构建与临时启动

[第 28 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39961798078) 全部成功，提交为 `cd618a276130def4b82712dcb87d47a5c6e1cbf5`。PMGR 组件通过 ARM64/iOS17 编译、完整分派表和原始绑定校验。完整 XNU、17 个原始组件的预链接、FAT 负载和 panic 参数路径检查均通过。实际 RSA 与 C 校验器再次通过 OS 的 1,483,785 块和 SystemOS 的 806,400 块验证。

产物保存在 `out/oneplus13t/actions/run-28/`。下载改用分段读取加速，范围长度和 ZIP CRC 全部通过。最终内核为 127,250,432 字节，SHA-256 为 `cec9bb67c88634b7965b2336916859115d51023035d6185edaf7180b52816bcc`；实际 FAT 中的内核完全相同。FAT 的 SHA-256 为 `f61fac4a1619358b63aab36ff6c7607d36c9b9ae4d66a7c28261f61a0257ca6b`。

本地直接检查 FAT，确认原始信任缓存与本地固定输入完全一致、ADT 包含 TrustCache 占位和平台代码限制、OS UUID 正确，启动参数为 `native-ufs-root=1 sheng-pmgr=2`，已去掉模式 12 和根卷审计停机参数。实际内核的 owner root 接受开关为 1，策略数量为 2；两个策略头的 UUID、镜像大小与摘要均匹配手机上已有镜像。AMFI 和 PMGR 的实际可执行段哈希仍与固定原始输入一致。分配记录重放检查通过：18 个映像、1,869 条记录、1,638 条参与分池，预算 240 时最大 27 槽，ASan/UBSan 无报错。

启动镜像为 `out/oneplus13t/boot/stage6-run-28-root-startup/boot.img`，86,339,584 字节，SHA-256 为 `2fe8d84262c86bb5da0975e8269e94b40830f25857aaf3be50a6d3170d9e2ef8`。封装解包与输入比对通过；UEFI、原机启动 DTB、v4 头和 160 MiB 内嵌负载容量保持一致。

用户确认手机进入 Fastboot 后，已核对序列号 `3B15BB01BAT00000` 和产品 `sun`，并临时启动该镜像。Sending 用时 1.969 秒、Booting 用时 0.337 秒，均为 OKAY；总用时 2.792 秒、退出码 0。日志为 `out/oneplus13t/logs/stage6-run-28-root-startup-fastboot.log`。没有刷写分区。当前只能确认传输和启动请求成功；PMGR 运行、SystemOS 挂载和 launchd 执行仍需下一张真机照片判断。


## 第 28 次真机结果：根卷接受通过，SystemOS 准备未返回

用户照片显示 `root authentication decision recorded` 之后继续完成 devfs、信号、BSD task、mountroot post hook 和 `bsd_init`，随后出现 `bsd_do_post - done`、`load_init_program enter` 与 `SystemOS mount enter`。屏幕没有 panic 标题，顶部 poll/timer 仍在刷新。底部较早的 `ether_family_init`、`net_init_run`、`setconf` 等内容来自环形日志；不能据此判断发生了重启循环。

这证明根卷接受阶段已继续执行，用户态启动准备已开始，但尚未证明 SystemOS 挂载成功或 launchd 已执行。`SystemOS mount enter` 包围整个 `native_owner_cache_prepare()`；其中包含 OS 设备认证复查、SystemOS 设备查询、copyout、实际 mount、vnode 查询、挂载后认证以及 boot manifest 发布。原有日志无法区分具体等待位置。

照片中的 `vm_free_delayed_pages: initialized 0 free pages` 不能作为系统剩余 RAM 为零的证据。按本次构建锁定的 [Apple XNU 源码](https://github.com/apple-oss-distributions/xnu/blob/d8b80295118ef25ac3a784134bcf95cd8e88109f/osfmk/vm/vm_compressor_backing_store.c)，`vm_swap_create_file failed` 是后台 swap 创建线程在函数返回失败后打印的日志；打开文件失败等情况都会走该返回路径。本配置尚无可写 Data/swap，但照片未提供失败 errno 或内存计数，不能将这行直接认定为 SystemOS 停滞的根因。

提交 `0d4aeff` 仅增加观测：在上述 SystemOS 调用边界使用已有 `boot_progress_root()` 更新日志和顶部最后阶段；进入准备函数后，原来的 CPU 状态行切换为 `free=... avail=... UFS=... err=...`。页数与 UFS 计数均为十进制，页大小为 4 KiB；这是软件计数的即时读取，字段可能来自相邻更新。原有 poll/timer 仍为十六进制。状态更新不访问设备寄存器、不取得 UFS 锁、不改变请求或认证状态。状态行按屏宽截断，防止覆盖最后阶段。

实际渲染器的 ASan/UBSan 测试和准备/隔离测试通过，覆盖新计数的格式、窄屏截断、ROOT 行保留、光标恢复和计数不被观察者改写。根卷认证、原始代码签名、挂载标志、只读 UFS 和设备树输入保持上一版配置。[第 29 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39969583173) 已启动，尚未生成新的启动镜像。

第 29 次构建在首轮 XNU 编译失败。完整日志确认 `kern_exec.c` 调用 `boot_progress_root()` 时缺少声明；该函数属于 `early_boot_progress.h`，此前文件只包含 `boot_progress.h`。提交 `4fde866` 在 SystemOS 补丁中补上正确的头文件。隔离补丁准备通过，直接从实际补丁生成的头文件在诊断开关为 0、1 时均通过 C11 严格语法检查，且调用文件在使用前包含该头文件。失败日志保存在 `out/oneplus13t/actions/run-29/logs/`。修复已推送重建；尚未执行本轮手机启动。

[第 30 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39971699941) 已启动，使用提交 `4fde8661799d728c0e1d86e37036f2c4e2ecfbfd`。


## 第 30 次构建与诊断镜像临时启动

第 30 次 Actions 全部成功，提交为 `4fde8661799d728c0e1d86e37036f2c4e2ecfbfd`。完整 XNU 编译、原始 PMGR 绑定、内核预链接、FAT 生成和 panic 参数路径检查均通过。产物位于 `out/oneplus13t/actions/run-30/`，下载范围、分段长度和 ZIP CRC 校验通过。

实际 FAT 内核与独立内核完全一致，大小为 127,250,432 字节。内核包含所有新增 SystemOS 阶段文字和五项 RAM/UFS 计数符号；ADT、原始信任缓存、根卷启动参数、owner trust 接受开关、两份策略身份以及 AMFI/PMGR 原始可执行段检查通过。实际分配记录重放仍为 18 个映像、1,869 条记录、1,638 条参与分池，预算 240 时最大 27 槽，ASan/UBSan 通过。

内核 SHA-256 为 `461beee763a751576727dabd000792c382ff04ec1c61ae9fede00febd8149cc1`，FAT SHA-256 为 `e2e7e1aaa1aadb39ce4750bd6ccab972bf160dc816f60041908b3753a8127347`。

启动镜像为 `out/oneplus13t/boot/stage6-run-30-systemos-progress/boot.img`，86,339,584 字节，SHA-256 为 `1a8a5498683e51e80165d1064c7402b45e566aea05786ccb14cae7699770033a`。封装解包与输入比对通过，UEFI、原机 DTB、v4 头和 160 MiB 内嵌负载保持一致。

用户此前确认手机已进入 Fastboot；本轮再次读到序列号 `3B15BB01BAT00000`、产品 `sun`，随后执行临时启动。Sending 和 Booting 均为 OKAY，分别耗时 1.964 秒与 0.337 秒，总用时 2.662 秒，退出码 0。日志为 `out/oneplus13t/logs/stage6-run-30-systemos-progress-fastboot.log`，没有刷写分区。

目前仅确认传输与启动请求成功。需新照片读取顶部 ROOT 阶段、free/avail 页数及 UFS/err 计数；若停住，再间隔约 30 秒拍摄同一区域以比较计数。SystemOS 挂载与 launchd 启动仍未验证。


## 第 30 次真机结果与社区移植对照：首个用户页访问

新照片最后阶段为 `SystemOS copyout enter`，scratch 地址是 `0x1000`。此前根卷认证返回 1，SystemOS UUID 查询已找到 `/dev/disk1s1`，设备号为 `0x01000002`。未出现 `SystemOS mount syscall enter`，因此等待位于四次 copyout 组成的区间；照片不足以区分具体哪一次。顶部空闲页约 74,160 页（4 KiB 页，约 290 MiB），UFS 读取计数为 241；这张静态照片不能确认计数是否持续变化，也不支持“内存已经耗尽”的判断。屏幕未显示 panic 标题。

按用户给出的 [UniXNU 设备列表](https://unixnu.com/zh/devices/)，定向查看了使用相同 iPadOS 17.7.11 输入且进度更靠前的移植：

- [umi 构建器，固定提交 3eb7257](https://github.com/reAAAq/UniXNU-umi/blob/3eb72578597d2ca16471b172d45eddc096a34a04/bringup/tools/build_umi_xnu.py#L165) 在 owner root 启动时明确要求 `CONFIG_XNU_NATIVE_PAN=y`，否则直接拒绝构建。设备页报告已到 Hello/设置；本次未独立验证该设备运行。
- [uke 完整配置，固定提交 cf55281](https://github.com/Allenwdk/UniXNU-uke/blob/cf552816de501906082405ebb0e355d8c70f7b60/configs/uke-full_defconfig#L27) 启用原生 PAN，设备页报告已运行 launchd。该仓库其他认证和 Data 方案不作为本轮改动。
- [tb128fu 配置，固定提交 0d55473](https://github.com/xVanTuring/UniXNU-tb128fu/blob/0d55473e5c3a60656a12123d4c2fa8ea4f4a7383/configs/tb128fu_defconfig#L43) 明确关闭 PAN，因为其 ARMv8.0 CPU 不支持这组指令。这个差异说明不能直接照搬完整设备配置。

本次使用的 [Apple copyio.c](https://github.com/apple-oss-distributions/xnu/blob/d8b80295118ef25ac3a784134bcf95cd8e88109f/osfmk/arm64/copyio.c#L90) 仅在 `__ARM_PAN_AVAILABLE__` 为真时，在用户访问前清 PAN、之后恢复 PAN。原生适配已有 `native-arm-pan.patch`，通过 `XNU_NATIVE_PAN` 为 BCM2837 构建目标声明该能力；13T 之前未开启它。对实际第 30 次内核 `_copyout` 的反汇编确认：检查地址之后直接进入 `__bcopyout`，没有 PAN 读写指令。

固定源码的 `start.s` 将 `SCTLR_EL1` 写为默认值，`proc_reg.h` 的默认值没有设置 SPAN 位。支持 PAN 的 CPU 在异常入口可因此置 PAN；若用户访问路径未临时清除它，权限异常可能反复发生，而缺页处理无法解除 PAN 保护。这与当前第一次写入用户 scratch 页时停滞相符，是本轮优先验证的机制。尚未读取真机该位置的 PAN/ESR/FAR，因此不能仅凭照片宣布根因已经实测确认。

提交 `f7549d0` 只在 `configs/oneplus13t_defconfig` 加入 `CONFIG_XNU_NATIVE_PAN=y` 和原因注释。现有配置解析器与实际 `xnu_env()` 检查通过，输出 `XNU_NATIVE_PAN=1`；owner root/SystemOS 选项保留，Data 挂载仍关闭。完整编译、最终指令检查及临时启动待完成。

[第 31 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39977287333) 已启动，提交为 `f7549d053c2b82952ea762a26bb1b85aedd48c3d`。


## 第 31 次：原生 PAN 镜像验证与临时启动

第 31 次 Actions 全部成功，产物位于 `out/oneplus13t/actions/run-31/`。分段下载约 57 秒，范围、长度和 ZIP CRC 校验全部通过。内核与实际 FAT 内嵌文件相同；ADT、原始 trust cache、根卷参数、两份策略、owner trust 开关和 AMFI/PMGR 原始可执行段检查均通过。实际分配记录仍为 18 个映像、1,869 条记录、1,638 条参与分池，预算 240 时最大 27 槽，ASan/UBSan 通过。

最终内核反汇编确认：`_copyin` 和 `_copyout` 都先读取 PAN，在实际 `__bcopyin`/`__bcopyout` 调用前执行 `msr PAN, #0`，返回后执行 `msr PAN, #1`。同一检查已用第 30 次实际内核验证，能拒绝缺失 PAN 切换的旧产物。这证明新配置确实进入执行代码，尚不代表真机已越过该路径。

内核 SHA-256 为 `42b85d96b615d586cdf3bf2cf2d79ba80337b4cb344d46549c10954e0ec80ecd`，FAT SHA-256 为 `52cae3eadad3252b08d101ad4e5f41576f5c8e85eda02da531196c8fa2661b21`。

启动镜像为 `out/oneplus13t/boot/stage6-run-31-native-pan/boot.img`，86,339,584 字节，SHA-256 为 `3f2af3df5432f50fd214e40c98114997a60fe4be761096fc054deb376631430d`。封装解包和实际文件校验通过，UEFI、原机 DTB、v4 头、零 Android ramdisk 和 160 MiB 内嵌负载保持一致。

用户确认进入 Fastboot 后，已再次核对同一序列号 `3B15BB01BAT00000` 和产品 `sun`，然后临时启动。Sending 用时 1.976 秒、Booting 用时 0.337 秒，均为 OKAY；总用时 2.600 秒，退出码 0。日志为 `out/oneplus13t/logs/stage6-run-31-native-pan-fastboot.log`。没有刷写分区。等待新照片确认是否越过 `SystemOS copyout enter`，以及挂载或 launchd 是否继续推进。


## 第 31 次真机：SystemOS 成功，tzinit 缺少可写 Data

照片显示最后阶段为 `exec process signature accepted`，根阶段 `SystemOS boot manifest returned`，序号 `0x1f`、返回值 0。panic 为 `tzinit[17] exited -- no exit reason available -- (signal 0, exit status 30)`，调用地址 `0xfffffff00bfdabf4`，启动约 20 秒。此前的 copyout 停点已消失；进程 17 和连续的 exec/signature 阶段说明已进入 launchd 之后的服务启动，但尚未得到稳定用户态或界面。

通过本地只读 apfs-fuse 库从同一 OS 原始镜像提取 `/usr/libexec/tzinit`，文件标识为 `TimeZoneUpdates-87.2.1`。提取器同时读出的 launchd 哈希为 `8cec9a3c44a443b08e977ccc5d577850316ad428c575dc01f09b018dbd5b6a25`，与原始输入锚点一致。tzinit 的错误分支在 `0x100005e18` 至 `0x100005e40` 读取 errno、检查 1–255 范围并传入 exit；程序包含 `/var/db/timezone/zoneinfo`、`icutz`、`localtime` 及 create_symlink 调用。退出码 30 对应 EROFS；具体哪一次文件调用失败尚无用户态日志。

下一候选复用上游 NativeRamBlock 的稀疏页读写和现有 Data 挂载代码，使用原始 private/var（排除 staged_system_apps）生成 256 MiB APFS，保留 uid/gid、权限与符号链接。真实卷 UUID 注入构建配置，DBRDISK1 打包结果须通过完整逻辑内容 SHA-256 回验；DarwinBoot 通过 PackedRAMDisk 传入。Data 仅写 RAM，重启后恢复初始种子，不启用 UFS 持久窗口。

本地已通过 7 项 ADT 检查和源码隔离检查。现有稀疏盘测试中旧的 2 GiB 上限断言与当前允许 1 TiB 的解析器不符；仅在临时测试副本中将越界值改为 1 TiB + 4096，4000 次差分读写及损坏输入、短复制、分配失败检查通过 ASan/UBSan。生产驱动未作更改。APFS 格式化、驱动链接与新镜像真机结果仍待本轮构建验证。

本地提交 `5277550` 已完成上述接线；256 MiB 稀疏样本通过现有 DBRDISK1 打包和完整逻辑 SHA-256 回验。用户已确认手机重新进入 Fastboot，并再次明确授权本次及后续修复的仓库推送和 Actions 构建。提交已推送，第 32 次构建（39985324701）已通过原始镜像校验与 RAM Data 生成，正在编译 XNU。当前尚未执行本轮临时启动。


## 第 32 次构建：Data 种子通过，移除跨设备链接依赖

[第 32 次构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39985324701)已完成真实 APFS Data 格式化及 NativeRamBlock 编译，最终内核链接缺少 `sheng_boot_watchdog_policy`。该调用来自通用 `zzz-boot-progress.patch` 的 Data 挂载后路径，对应 sheng 设备的可选 launchd 服务禁用策略，当前 13T 未使用这些启动选项，也没有包含该实现。提交 `d75ba0b` 在 13T 的隔离源码补丁中移除这段调用，保留 Data 挂载、错误处理和进度记录。补丁应用及 8 项现有内核构建测试通过；[第 33 次构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39988002937)正在验证最终链接。

第 32 次真实种子位于 `out/oneplus13t/actions/run-32/oneplus13t-xnu-32/ram-data/`：逻辑容量 268,435,456 字节，打包后 1,003,616 字节，卷 UUID 为 `CBCABAE2-8CE9-4DCB-971F-F3F68F2A7B26`。39 个原始文件共 611,715 字节，属主和权限均已逐项核对。下载后独立检查编码哈希、完整逻辑 SHA-256 和只读 APFS 解析通过；解析出的 UUID 与 macOS 报告一致，卷为未启用 FileVault 的 OwnerData。重建将产生自己的配套种子和 UUID，不能混用不同构建的内核与 Data。


## 第 33 次：RAM Data 候选检查通过并临时启动

[第 33 次构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39988002937)以 `d75ba0b` 完成，全部步骤成功。上一轮缺失的 sheng 专用策略调用已从实际内核中消失，Data mount enter/returned 诊断仍保留。最终内核为 127,320,064 字节，含 17 个原版预链接组件；原版安全组件代码、两份根策略身份、trust cache 和启动参数检查通过。NativeRamBlock 的种子查询、读写和 Data 挂载状态符号均已链接，copyin/copyout 的 PAN 清除与恢复仍包围实际复制调用。18 个映像共 1,870 条 kalloc 类型记录，1,639 条参与分池；预算 240 的最大槽位为 27，原始预算算法 ASan/UBSan 重放通过。

实际 FAT 中的 Data 与上传种子逐字节一致，逻辑容量 268,435,456 字节，压缩打包后 1,003,616 字节，卷 UUID 为 `578EFED6-C632-4032-8AFB-6598EC3F66D3`。独立 APFS 解析得到相同 UUID，完整逻辑 SHA-256 为 `4195d9243ea4a72b478ae12bfa359a2b261f07e49b6cce9d51c54c5e285296a3`；内核中包含此 UUID，ADT 包含 PackedRAMDisk，启动配置通过 initrd 加载对应文件且没有持久化参数。

内核 SHA-256 为 `f2f88abc43a3d6411733a3dd44bb473f1c55647239b5f0c26a460ddf3184ef2d`，FAT SHA-256 为 `400bcf262df12c604e37c0035526978bf9f0848b6fe050305307b7c0ed5f2612`。启动镜像位于 `out/oneplus13t/boot/stage6-run-33-ram-data/boot.img`，86,925,312 字节，SHA-256 为 `f81f5d3c9f8d89b946764e474ee5f60e0ce2ff175c0a8b463b411ba60b41048e`。封装检查通过，v4 头、160 MiB 内嵌 FAT、UEFI 和原机 DTB 均符合预期，Android ramdisk 字段为空。

只读 Fastboot 查询确认设备 `3B15BB01BAT00000`、型号 `sun` 后，已执行 `fastboot boot`：Sending 1.988 秒、Booting 0.337 秒，均为 OKAY，总计 2.668 秒。日志为 `out/oneplus13t/logs/stage6-run-33-ram-data-fastboot.log`。本轮没有刷写分区；Data 写入仅保存在 RAM，重启后恢复初始种子。当前只确认镜像发送和启动请求成功，Data 真正挂载、tzinit 正常退出及后续用户态运行仍需手机照片验证。


## 第 33 次真机：watchdogd SIGTRAP 与第 34 次临时服务策略

新照片显示 `watchdogd[144] exited -- exit reason namespace 2 subcode 0x5`，最后阶段为 `exec process signature accepted`。SystemOS boot manifest 返回 0，序号 0x1f，age 为 0x65，约 101 秒。页面没有此前记录的 fatal exception。当前候选已经执行到 Data 挂载之后的服务启动路径，未再停在 tzinit；没有单独采集 tzinit 的成功退出记录。

固定 [XNU reason.h](https://github.com/apple-oss-distributions/xnu/blob/xnu-10063.141.1/bsd/sys/reason.h) 定义 namespace 2 为 OS_REASON_SIGNAL，[signal.h](https://github.com/apple-oss-distributions/xnu/blob/xnu-10063.141.1/bsd/sys/signal.h) 定义 5 为 SIGTRAP。两份官方文件已实际读取核对，因此本次并非 watchdog 超时 namespace。

从同一原始 OS 只读提取的 watchdogd 在 `0x100006768` 查找 IOWatchdog；没有匹配服务时，在非虚拟机分支进入 `0x10000aaf8`，通过 `_os_crash` 和 `brk #1` 报告无法查找 watchdog KEXT。当前最终内核没有 IOWatchdog 提供者。原始 com.apple.watchdogd.plist 启用了 `_PanicOnCrash/PanicOnConsecutiveCrash`，与当前进程退出触发内核 panic 的现象一致。照片没有用户态异常 PC，因此缺少后端仍是有代码证据支持的首要解释，未把具体分支当作现场捕获结果。

提交 `57c36e5` 在新建的临时 APFS Data 中写入 `db/com.apple.xpc.launchd/disabled.plist`，唯一条目为 `com.apple.watchdogd=true`，并创建空的 disabled.migrated 标记。两文件权限为 0644；源任务 Label、ProgramArguments 和 panic 策略必须与固定系统一致，否则停止。现有策略文件和符号链接路径均拒绝覆盖。原始系统文件、watchdogd、launchd 及内核 panic 条件均未修改。此策略仅用于硬件后端尚未实现的 bring-up，恢复 watchdog 功能仍需实际驱动适配。 同一原版 launchd 的 `0x100047090` 对 disabled.migrated 调用 stat，成功即跳转到 `0x100046fd4` 加载 disabled.plist；这确认空标记足以选择现有策略加载路径。

本地 3 项回归检查、实际原始任务 plist 检查通过，云端检查已接入同一测试。[第 34 次构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/39991765255)正在运行；用户已确认重新进入 Fastboot。后续先从实际 APFS 种子读回策略，再临时启动；物理 UFS 写入继续关闭。


## 第 34 次：策略产物核对与临时启动

第 34 次 Actions 全部成功。下载范围、长度与 ZIP CRC 检查通过；从实际 FAT 提取的内核和 Data 与上传文件完全一致。独立解析实际 APFS 后，disabled.plist 只有 `com.apple.watchdogd=true`，disabled.migrated 为零字节。内核仍含 17 个原版预链接组件，原始安全代码、两份根策略、trust cache、PAN 切换及 Data 挂载诊断均通过检查。kalloc 共 18 个映像、1,870 条记录、1,639 条参与分池，预算 240 的最大槽位仍为 27。

Data UUID 为 `924B8B8B-321B-45B9-AE49-3862B0AE81F2`，256 MiB 逻辑镜像打包为 1,007,712 字节；完整逻辑 SHA-256 为 `b12d2639f31e835ff42fa59dba79762b9d49c3dda856234a6c0624447d5fb7e6`，并已核对内核中的卷 UUID。仍从原版 private/var 保留 39 个文件共 611,715 字节及其属主和权限。

启动镜像位于 `out/oneplus13t/boot/stage6-run-34-watchdog-policy/boot.img`，86,925,312 字节，SHA-256 为 `6714d95dffd0f55550009e6920220ff0c4d83964cd4c69e07eff05e49748537f`。封装解包检查、v4 头与文件哈希通过；UEFI、原机 DTB 和 160 MiB 负载布局保持一致。

用户确认重新进入 Fastboot 后，再次只读核对设备 `3B15BB01BAT00000` 和型号 `sun`，随后执行临时启动。Sending 1.981 秒、Booting 0.337 秒，均为 OKAY，总计 2.613 秒，退出码 0。日志为 `out/oneplus13t/logs/stage6-run-34-watchdog-policy-fastboot.log`。没有刷写分区。当前等待新照片确认是否越过 watchdogd 停点；硬件 watchdog 尚未实现，Data 修改随重启清除。

## 第 35 次候选：Stage 7 用户态服务与 CPU 显示

前六阶段及本轮继续使用 iPadOS 17.7.11（21H461，iPad7,1 / j120ap）、XNU 10063.141.1。参考 [UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng/tree/ab3121e766f68832c90370ae2dd007284d9510d8) 的显示与临时 KeyStore 接线，使用当前固定的 UniXNU 通用驱动源码。Pong 与 Pandora 的 iOS 16 实现仅作设计参考，未混用其内核或驱动 ABI。

本轮加入原版 IOSurface、IOMobileGraphicsFamily、IOHIDFamily、IOHIDEventDriver 及依赖闭包，启用 NativeLegacyDisplay 的 CPU framebuffer 路径。构建脚本直接审查固定 Apple kernelcache：核对原版可执行段、358 项虚表、继承关系及绑定函数指令，再检查编译所得对象；不再依赖 Sheng 私有的预链接候选与旧 QEMU 产物。对象大小沿用同版原始类 ABI，SM8750 上的实例创建与生命周期尚待验证。

板级服务从实际 GOP 获取地址、尺寸及 stride，交接后启动日志停止覆盖系统帧，panic 保留显示能力。原版 HID 服务加载不等于触摸设备适配。临时 AppleKeyStore 状态服务只在 ADT 声明 PackedRAMDisk 临时存储且明确启用时注册，不提供密钥、密码或数据保护操作，不能用于安全存储。OS/SystemOS 仍保持原版，UFS 写入保持关闭。

DarwinBoot 连续内存请求从 512 MiB 提至 1 GiB；实机 DT 存在足够大的高地址 RAM 区间，加载器仍必须从真实 UEFI 常规内存分配成功后才启动，不覆盖保留区。256 MiB RAM Data 继续采用稀疏页存储。1 GiB 的实际分配与运行尚待本轮实机验证。进程日志增加 PID、名称和退出状态，用来区分正常多进程执行与重启循环。

本地原版显示 ABI 审查、全部九项 ADT 检查、framebuffer 交接及 panic 的 ASan/UBSan 检查通过。复用 NativeKeyStoreEvents 边界测试通过；Linux GCC 测试运行额外预包含 cstdint，并关闭测试桩的缩进告警，驱动源码未改。完整 iOS 编译、预链接和硬件显示结果另行记录，当前不声称桌面可用。

### 本轮新增验收目标：Logo 与实际系统界面

用户要求本轮显示 Apple Logo，开机并至少进入 Setup，可参考官方 MobileGestalt / Skip Setup。已按 [MobileGestalt](https://unixnu.com/guide/mobilegestalt) 补齐 iPad7,1/J120、pad artwork、显示倍率及无机械 Home 键的用户态身份，硬件 compatible 保留 oneplus,pkx110/qcom,sm8750。采用参考移植的开发环境状态字段，不代表手机具有 Apple 的安全硬件。构建为每个全新 RAM Data 候选生成独立平台种子，填充 unique-chip-id/chip-id，供 IOPlatformUUID 生成；它是该候选的合成平台标识，不是 Apple ECID 或手机熔丝值，同一镜像重启不变。

Data 准备会清除三个 MobileGestalt 缓存路径，创建容器目录，并设置防自动息屏偏好；保留原始 SetupDone 等状态。[Skip Setup](https://unixnu.com/guide/skip-setup) 已接入现有可选 payload 工具，本候选默认不跳过。用户确认手机已进入 Fastboot，可在镜像检查通过后临时启动。

AppleLogo 来自固定 IPSW 的 Firmware/all_flash/applelogo@2732~ipad.im4p，原始 SHA-256 为 de55e7b7a4eff459118f8a4ec9af79b017cfdbfec4c5b079346e414c68ff1fba。构建期校验身份、iBootIm checksum、230×284 灰度/透明度与 LZSS 解码长度，生成内核使用的头文件，不将 Apple 图片提交 Git。XNU 入口在实际 GOP 上居中显示原版 Logo，日志仍记入阶段缓冲，panic 可覆盖 Logo；系统呈现后诊断绘制让出 framebuffer。Logo 出现只证明启动显示路径运行，Setup/SpringBoard 必须以实际用户态画面验证。

新增十项 ADT、四项 RAM Data 策略测试通过，Logo/显示交接/panic 的 framebuffer ASan/UBSan 测试通过。原版 Logo 提取图已人工检查。完整 iOS 构建及实机界面仍在推进。

第 35 次 Actions（40002433110）已完成原始输入、根窗口策略、Data 种子及原版显示静态 ABI 检查，停在新增显示驱动的编译：复用的 XNU `-Weverything` 将编译记录中缺失的 `EXPORT_HDRS/libsa` 搜索目录升级为错误。已保留完整 ABI/目标参数，改用参考驱动的 `-Wall -Wextra -Werror` 警告集合。日志前面的 bootstrap 未解析驱动符号是生成编译记录时的预期中间结果，后续 archive 编译错误才是本次终止点。第 36 次将合并该修复、原版 Logo 与用户态身份改动。

### 第 37 次：显示后端构建通过并临时启动

第 36 次（40004316536）停在 Xcode 16.4 不支持的 `-Wno-unnecessary-virtual-specifier`；提交 `cead04f` 删除该选项。[第 37 次构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40007131314)全部成功。NativeLegacyDisplay、Stage7Probe、NativeKeyStoreEvents 的 iOS 17 对象检查、原版显示 ABI 绑定、最终链接及 panic 参数检查均通过。

下载后的实际 FAT、内核、ADT、trust cache 和 APFS 种子检查通过。内核为 127,664,128 字节，含 29 个原版可执行组件；IOHIDEventDriver 是无独立可执行文件的配置组件，已从实际预链接元数据确认存在。AMFI、PMGR、IOHIDFamily 和 IOMobileGraphicsFamily 的原版可执行段保持一致。原始 Logo 的全部像素位于实际内核中，CPU 呈现与临时 KeyStore 接线均已链接；ADT 的 1 GiB 请求、iPad 身份和临时存储标记符合配置。30 个映像共 2,319 条 kalloc 类型记录，2,081 条参与分池；预算 240 的最大槽位为 28，原算法 ASan/UBSan 重放通过。

Data 卷 UUID 为 `DCA82E33-8DB3-4192-A510-B1A9C6903118`，256 MiB 逻辑镜像打包为 1,015,904 字节。实际 FAT 中的种子与上传文件一致，完整逻辑哈希及内核中的 UUID 检查通过。只读 APFS 解析确认仍仅停用 watchdogd，三个防自动息屏偏好已写入，默认未跳过 Setup。另从原始 OS 核对 `Setup.app` 和 `SpringBoard.app` 均位于只读系统卷，不受 Data 排除 staged_system_apps 的影响。

完整镜像为 `out/oneplus13t/boot/stage7-run-37/boot.img`，87,916,544 字节。封装回验、实际文件哈希、Android v4、160 MiB 内嵌 FAT 和空 Android ramdisk 字段检查通过，UEFI、DTB 与 BootShim 布局保持一致。只读核对设备 `3B15BB01BAT00000`、型号 `sun` 后执行 `fastboot boot`：Sending 2.011 秒、Booting 0.338 秒，均为 OKAY，总计 2.667 秒，退出码 0。日志位于 `out/oneplus13t/logs/stage7-run-37-fastboot.log`。

本轮未刷写分区。当前确认镜像发送和临时启动请求成功，等待手机画面验证 Logo、显示服务和 Setup；触摸、GPU 加速及安全密钥存储尚未实现。Data 修改仍随重启清除。

### 第 37 次真机：持续显示 Logo

用户反馈一直停在 Apple Logo，尚无设置界面。第 37 次在绘制 Logo 后永久屏蔽普通日志，因此现有画面无法区分内核停滞、服务启动失败与进程反复退出；Logo 本身只确认 XNU 早期绘制路径运行。

下一候选保留 Logo 上方的阶段、定时器/内存/UFS、显示服务状态和最后退出进程；观察线程运行 30 次仍未交接显示时，展开最近阶段并继续启动。显示状态和最后一次进程退出独立保存，避免被后续 exec 日志冲掉。还修复首次画面复制失败后诊断仍被关闭的路径：尚无成功帧时释放显示占用；成功帧和 panic 仍受保护。这是源码中确认的条件性缺陷，尚未证明就是本次真机停点。

显示初始化、HID/IOSurface 加载、用户客户端和 GOP start 的入口均记录状态；ADT 补齐与实际未旋转 GOP 一致的 display-rotation=0。framebuffer 的 ASan/UBSan 检查覆盖 30 秒回退、首帧失败恢复、成功交接后的像素保护、持久退出记录及 panic；10 项 ADT 测试通过。此次未根据 Logo 画面推断具体服务故障，也未扩大服务禁用列表。

### 第 38 次：诊断候选构建通过并临时启动

[第 38 次构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40011668869)以 `e46eb16` 完成，全部步骤成功。实际 FAT 中的内核、ADT、trust cache、根策略和 RAM Data 配套检查通过，原版安全、显示及 HID 可执行段保持一致。内核为 127,664,128 字节，仍含 29 个原版可执行组件及 IOHIDEventDriver 配置。Data UUID 为 `37B0C3E1-BE3F-471E-BBCE-CDB05ADA267B`，256 MiB 逻辑镜像打包为 1,015,904 字节；实际 APFS 读回确认仅停用 watchdogd，默认未跳过 Setup。

新增显示状态接口、首帧失败恢复接口和 display-rotation=0 均已核对实际负载。编译器将固定诊断提示展开成逐字调用，因此字符串搜索未命中；反汇编确认 30 次轮询比较分支及完整提示字符序列均保留。此处是检查方法的修正，没有为此修改内核或重新构建。

完整镜像为 `out/oneplus13t/boot/stage7-run-38/boot.img`，87,916,544 字节。封装回验、实际哈希和 Android v4 头检查通过，UEFI、原机 DTB、BootShim 与 160 MiB 内嵌 FAT 布局保持一致。用户重新确认 Fastboot 后，只读查询设备 `3B15BB01BAT00000` 和型号 `sun`，再执行临时启动：Sending 2.007 秒、Booting 0.337 秒，均为 OKAY，总计 2.644 秒，退出码 0。日志位于 `out/oneplus13t/logs/stage7-run-38-fastboot.log`。

本轮未刷写分区，物理 UFS 写入继续关闭。当前等待手机新画面；成功发送镜像不代表已经进入 Setup，诊断回退也依赖观察线程继续运行。

### 第 39 次候选：补齐进入初始化向导的运行条件

第 38 次用户反馈日志跑完后仍停在 Logo。本轮对照固定 iPadOS 17.7.11 的 [UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng/tree/251b291adf941b9953fe3ae66a808b9b626e164d)、[UniXNU-tb128fu](https://github.com/xVanTuring/UniXNU-tb128fu/tree/0d55473e5c3a60656a12123d4c2fa8ea4f4a7383) 和通用显示库。Pong 使用 iOS 16，仅作为设计参考。现有预链接依赖已包含参考的大部分原版组件，未接入不适用于 SM8750 的 GPU 或外设寄存器实现。

DarwinBoot 请求增至 4 GiB，临时 APFS Data 增至 1 GiB。13T 实际 DT 的高地址 RAM 存在 6 GiB 区间；加载器仍须从真实 UEFI ConventionalMemory 成功分配连续窗口，本候选准备时尚未验证真机分配，后续第 39 次已用此配置进入系统界面。Data 使用现有稀疏页后端，1 GiB 低于其 2 GiB 易失卷上限；重启后仍恢复种子。新增同版 migration 偏好避免升级迁移，保持 Setup 完成标记不变。

临时 launchd 策略沿用现有文件方式，增加 identityservicesd、locationd、CommCenter、bluetoothd、PerfPowerServices、iomfb_fdr_loader 和 iconservicesagent。前两项涉及同版参考记录的 SpringBoard/chronod/liveactivitiesd 同步等待链，后续项对应缺少硬件后端或参考机上的反复退出。加上 watchdogd 共八项；每项必须匹配当前原始任务的 Label 和完整 ProgramArguments，匹配失败即停止。此策略不代表已在 13T 捕获相同等待栈，停用图标渲染服务也可能使缺少缓存的图标留白。原始系统任务 plist 不修改。

IOHIDEventDriver 改用参考的匹配加载接口，等待 IOHIDResource 并记录结果。显示库借用 [NativeMobileDisplay 8666a995](https://github.com/UniXNU/NativeMobileDisplay/tree/8666a9950c9699b368931d18cac92c0fdb2ce9c0) 的 work-loop 定时器，向原版客户端发送实际时钟驱动的 60 Hz 软件刷新通知，发布对应固定节奏。它用于软件渲染调度，不代表已适配物理面板 vblank。原版虚表和刷新函数绑定继续在编译期核对。关闭额外 kprintf spam，并使用同版参考的 -no_corpses，避免反复崩溃时收集大型 corpse 占用启动资源。

Sheng 的四处 21H461 用户态兼容修复已与当前磁盘原始指令逐字节核对：AttentionAwareness 初始化锁等待、PosterBoard 两处数据保护属性约束、无蓝牙后端时 BTAudioHALPlugin 的忙重试。内核仅在 ephemeral-storage=1、完整原页通过签名校验且文件名/偏移/原始字节全部匹配时修改内存页，并同步指令缓存；磁盘系统文件不变。实现采用固定四项表，不开放任意地址或启动参数补丁。PosterBoard 调整只适用于当前未实现数据保护的临时卷，不能作为安全存储能力。

新测试直接执行补丁中的兼容函数和显示定时器代码，覆盖非临时环境拒绝、错误文件/偏移/字节、修改范围、重复应用、无订阅者、迟到时钟、定时器释放及固定刷新属性；ASan/UBSan 通过。本地运行关闭 LeakSanitizer，因为受控执行环境不支持其进程跟踪，地址和未定义行为检查仍开启。五项 Data 测试、十项 ADT 测试和隔离源码/驱动补丁复用测试通过。新增内核补丁与现有相关补丁已在固定 XNU 原始文件上共同应用成功。完整 iOS 编译和 Setup 真机结果另行记录。

### 第 39 次：构建、产物检查与临时启动

[第 39 次构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40017111424)以 `02c7ccd` 完成，全部步骤成功，包括新增兼容函数和刷新定时器的主机检查、显示驱动 358 项接口布局检查及原生 panic 参数检查。最终内核为 127,668,224 字节，含 29 个原版可执行组件和 IOHIDEventDriver 配置。实际 FAT、ADT 的 4 GiB 请求、trust cache、两份根策略及原版安全/显示/HID 可执行段均通过核对。

Data UUID 为 `A752350A-AB19-41D8-ADF9-01485A68BA56`，1 GiB 逻辑 APFS 打包为 1,020,016 字节，完整逻辑哈希通过。独立 APFS 读回确认八项 disabled 策略、空迁移标记、21H461 migration 偏好和禁止自动暗屏设置；两份 Setup 完成偏好文件均不存在。原始系统输入保持不变。

最终机器码保留了四条固定兼容规则、临时存储开关及原始代码页签名验证后的调用；完整验证且无 taint 才进入修复，修改后调用 cache_sync_page。实际显示虚表第 301 项指向新的刷新属性实现，定时器回调使用真实系统时钟并调用原版通知函数。30 个映像共 2,319 条 kalloc 类型记录，2,081 条参与分池；预算 240 的最大槽位为 28，原算法 ASan/UBSan 重放通过。

完整镜像为 `out/oneplus13t/boot/stage7-run-39/boot.img`，87,924,736 字节。封装回验和实际哈希通过，Android v4 头、空 Android ramdisk 字段、UEFI、原机 DTB、BootShim 与 160 MiB 内嵌 FAT 布局核对通过。用户确认 Fastboot 并授权本轮临时启动后，只读核对设备 `3B15BB01BAT00000`、产品 `sun`，再发送镜像：Sending 2.007 秒、Booting 0.337 秒，均为 OKAY，总计 2.700 秒，退出码 0。日志为 `out/oneplus13t/logs/stage7-run-39-fastboot.log`。

本轮未刷写分区，物理 UFS 写入仍关闭，Data 修改随重启清除。临时启动完成时尚待手机反馈；后续已确认进入系统界面，见下一节。GPU、触摸和无线外设仍未适配。

### 第 39 次真机：进入系统界面，触摸待适配

2026-10-24，用户在第 39 版临时启动后反馈“成功进入系统”，同时确认触摸没有反应。本次据此记录为系统图形界面启动通过：UEFI、DarwinBoot、XNU、只读 OS/SystemOS、临时 Data、原版用户态和显示路径已共同推进到系统画面。反馈未明确区分向导页面与桌面，因此不额外登记“已完成初始化向导”或“桌面应用可交互”。

这次运行使用 4 GiB 内存窗口请求、1 GiB RAM Data、CPU framebuffer 呈现和 60 Hz 软件刷新配置。镜像内容及调用路径此前已核对；此次反馈增加了整机界面启动的证据，不等于可用内存容量、实际帧率、每项兼容修复或所有系统服务都已逐项实测。

触摸无响应符合当前代码范围：已接入 IOHIDFamily / IOHIDEventDriver，尚无 13T 触摸控制器的初始化、硬件事件读取和 HID 触摸报告路径。后续需要完成该输入链路，再验证点击、滑动、坐标方向以及向导和应用交互。UEFI 的侧键候选与 iPadOS 触摸输入属于不同阶段，不能互相替代。

README 已汇总当前全部已支持的启动、运行、存储、显示、诊断和构建能力，并单列部分支持与未完成项。此次只更新文档，不重建或重新启动镜像；`stage7-run-39` 保留为已进入系统界面的基线。物理 UFS 写入继续关闭，Data 随重启恢复种子，GPU、触摸、无线外设和安全存储仍未完成。

### 第 48 次真机：进入系统后出现 UFS 读取超时

2026-10-26，使用 `fastboot -s 3B15BB01BAT00000 boot` 临时启动 `out/oneplus13t/boot/stage7-run-48/boot.img`，没有刷写分区。镜像为 87,945,216 字节，SHA-256 为 `ed302c539495dcae18e21fefe0a424d4f09f2b5f480741dbd5b5f6f7ab44a9fe`。设备返回 `product: sun`、`is-userspace: no`；Sending 和 Booting 均为 OKAY，总计 2.631 秒，日志保存在镜像目录的 `fastboot-boot.log`。对应内核来自设备提交 `e6435b2bda6e91431f3bc0c442d1ff9c47be1451` 的 Actions build 48。

用户确认短暂进入系统，但触摸、音量键、电源键短按和亮度调整均无响应，随后 panic。照片显示最后阶段为 `stage7: system frame copied`，消息为 `UFS ROOT FAILURE: root window read failed`，由 `NativeUfs.cpp:1340` 的诊断函数进入 panic。关键值如下：

| 现场字段 | 观察值 |
| --- | --- |
| 返回值 | `e00002d6`，即读取超时 |
| 请求 / 已读取次数 / 失败次数 | `298005` / `297989` / `1` |
| 轮询次数 | `polls=1` |
| 耗时 / 期限 / 时钟频率 | `1c342e9` / `124f802` / `124f800`，约 1.5403 秒 / 1 秒 / 19.2 MHz |
| 轮询时保存的状态 | `dbSeen=1`、`isSeen=0`、`ocs=0f` |
| 失败后的寄存器与 DMA 快照 | `db=0`、`is=1`、`DMA ocs=0`、`rsp=21000000` |

代码先读取 doorbell 和完成状态，再检查截止时间；两者之间若发生调度延迟，旧代码会依据先前的忙状态直接返回超时。照片中的前后状态与这条竞态路径一致。失败快照采集晚于轮询，也不是原子的；现场没有调度跟踪，尚不能确认是哪段执行造成了长间隔。SMMU 的 `cb=400->400` 没有显示这次请求新增的该位错误，不能单凭这个已有状态判定 SMMU 是根因。

驱动提交 `7ae6c0283f590d6f82ddacee103fa11dc96c3ec5` 在发现到期后再进行一次完整状态采样。确认 doorbell 已清除、OCS 有效后，仍走原有响应、任务标记、LUN、长度和数据校验；仍被控制器占用、未接受或报告硬件错误的请求继续隔离。新增用例先在旧代码上复现误超时，再在修复后通过。`TransferPoll` 和实际 `RootCommands` 的 ASan/UBSan 检查通过，覆盖 SM8750 只读路径及共享实现的其他编译配置。格式 2 的 18 个组件、版本固定及 ADT 检查通过；完整 `test-stage6.py` 也通过，包括 21 处生产 ARM64 汇编检查、队列与协议边界、根窗口读取和 SMMU 测试。随后已完成第 49 次内核构建（见下一节），真机复测仍待进行，三个新增外设尚未通过硬件验收。


### 第 49 次：UFS 完成状态复查候选已构建

[第 49 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40327493773) 全部成功。源码固定为设备 `be18db0025fbde66ffd0a55302f9c1bc0fe3c122`、主仓库 `0853a79ade7da1611e3f757f384cd43d1d7852f2`、驱动 `7ae6c0283f590d6f82ddacee103fa11dc96c3ec5`。18 个组件、UFS 回归、原版接口绑定、完整内核编译与预链接均通过。内核位于 `out/oneplus13t/actions/run-49/kernel/kernel.macho`，127,778,816 字节，SHA-256 为 `ee6a0a0b5d1806965c263b6067c32b77af86e8f858e476f0e33a7c0d4fe4c3fe`。

使用同次构建的信任缓存及 RAM Data，复用未变的 UEFI 固件，执行 `./unixnu payload` 和 `./unixnu bootimg`。最终镜像为 `out/oneplus13t/boot/stage7-run-49/boot.img`，87,945,216 字节，SHA-256 为 `5bceb7c3cac31cafde66d8b349c0fec547684aa16e7266645af544a7ae20564f`。Android v4、空 Android ramdisk、160 MiB 内嵌 FAT 与 stock DTB 的封装回验通过；FAT 读回核对了内核、信任缓存、Data、三个外设启动参数及 ADT 的 4 GiB 请求、根 UUID 和内存映射占位项。

第 48 次镜像和启动日志继续保留。构建与封装通过时，第 49 次尚未上机；随后的实测见下一节。

### 第 49 次真机与后续输入测试候选

2026-10-26，用户授权后，以 `fastboot -s 3B15BB01BAT00000 boot` 临时启动上述第 49 次镜像。发送 85,884 KB，用时 2.012 秒；Booting 用时 0.337 秒，均返回 OKAY，总计 2.674 秒，没有刷写分区。启动后设备退出 fastboot，日志为 `out/oneplus13t/boot/stage7-run-49/fastboot-boot.log`。用户反馈“不再panic了，但是这些功能依然不可用”。本次据此记录为观察期间未复现第 48 次的 panic；未取得持续时长或完整运行日志，触摸、音量键、电源键短按和亮度仍未通过实测。

按用户要求拉取并合并官方 UniXNU `ae68700`，参考[跳过 Setup](https://unixnu.com/zh/guide/skip-setup)和[输入移植](https://unixnu.com/zh/porting/input)指南继续准备候选。上游的 J120AP / product-id 身份、嵌套 ADT 节点及 XNU 补丁与本地 13T 组件共同保留；格式 2 检查已确认补丁可以顺序应用，既有硬件 compatible 和 4 GiB handoff 请求仍在。

RAM Data 生成步骤在新卷已挂载时，合入上游 `seed-data-skip-setup.py` 的五组偏好，标记 Setup 完成，关闭 mini-buddy、云配置入口和自动暗屏，保留原有无关键、mobile 所有权与 0600 文件权限。`ram-data/seed.json` 记录 `setup_skipped=true`。这一步发生在 macOS 的种子准备阶段，因此 Linux 本地封装可直接使用同次构建的成品种子；此路径没有调用 payload 的 `--skip-setup` 二次编辑选项。原始 OS/SystemOS 镜像仍只读，Data 仍随重启恢复。

触控设备的报告描述符改为上游已实测的键盘集合在前、触控集合在后，实际触点仍来自 S3910。该排列用于原版通用 HID 事件驱动的匹配，不代表已确认这就是 13T 无触摸的唯一原因。候选还开启 `pagani-peripheral-status=1`：系统画面顶部保留 `KEYS`、`TOUCH`、`PANEL` 三行，显示初始化阶段、十六进制结果 `r`、十六进制采样值 `v` 和十进制成功报告或 DSI 命令数 `n`。状态每秒以及每次系统画面复制后刷新；普通启动日志继续遵守显示交接，panic 画面不受覆盖。

主机检查已通过 Setup 偏好合并及权限、HID 应用集合顺序和报告长度、触点释放、按键消抖、SPMI/GCC/DSI 模型，以及状态绘制的边界、开关和 panic 保护。完整构建和镜像读回结果见下面的第 50 次记录；直接进入 SpringBoard 及外设响应仍需真机观察。


### 第 50 次：跳过 Setup 与外设状态候选

[第 50 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40337200766) 全部成功。源码固定为设备 `1e98cc4c10c86904d7cafc6cb98dc4a29538628d`、主仓库 `7394044ed7d3e55c94a74890866b085c48f5cde3`、驱动 `a7501893746fea0ab61e7e6541565b56b7d3726b`；SM8750 公共包仍为 `9e90b16861612c0251c453ccbf6cf10592ea87e2`。18 个组件、格式 2 与 UFS 回归、输入和显示对象的原版 ABI 绑定检查、完整内核编译及预链接均通过。内核为 `out/oneplus13t/actions/run-50/kernel/kernel.macho`，127,782,912 字节，SHA-256 为 `c4852b897e2400416ece72e8fd76b8daa9c6ba45c8fd82d71b375ce22d1448ae`。

同次生成的 RAM Data UUID 为 `2B96615F-06A6-42D2-8831-00359E87D78C`，1 GiB 逻辑镜像打包为 1,032,304 字节。打包格式和完整逻辑哈希通过检查；独立 APFS 读回确认五组 Setup 偏好、21H461 migration 标记、防自动暗屏、UID/GID 501 和 0600 权限，内核中的 Data UUID 也一致。`seed.json` 的 `setup_skipped=true` 与实际内容相符。`payload.json` 中 `skip_setup=false` 仅表示本地未使用二次编辑选项，已在云端写好的偏好保留在实际镜像中。

使用同次内核、信任缓存和 Data，复用未变的 UEFI，执行 `./unixnu payload` 和 `./unixnu bootimg`。最终镜像位于 `out/oneplus13t/boot/stage7-run-50/boot.img`，87,949,312 字节，SHA-256 为 `2ff4b9bfc572c85940cac96490dbca24c4c75121c451c3f488202831de8497c8`。Android v4、空 Android ramdisk、160 MiB 内嵌 FAT 读回通过；实际负载的内核、信任缓存、Data、ADT、4 GiB 内存请求、根 UUID、J120AP/product-id 和四个外设启动参数均与报告及配置一致。第 49 次镜像继续保留。

2026-10-26，在已连接的 `3B15BB01BAT00000` 上读取到 `product: sun` 和 `is-userspace: no` 后，用 `fastboot boot` 临时启动第 50 次镜像。发送 85,888 KB 用时 1.979 秒，Booting 用时 0.337 秒，均为 OKAY，总计 2.579 秒，没有刷写分区。输出保存在该镜像目录的 `fastboot-boot.log`。这确认引导器接受了镜像；是否进入 SpringBoard，以及 `KEYS / TOUCH / PANEL` 状态和实际外设响应，等待手机观察反馈。


### 第 50 次锁屏与触控故障定位

用户照片确认第 50 次已显示壁纸、日期时间和底部手势条，进入锁屏，跳过 Setup 生效。照片第一行显示 `PMIC sample r=0 ... n=8`，用户观察到音量键和电源键操作会增加计数，并进一步确认电源键短按可亮灭屏、长按可打开关机界面。音量变化的实际系统效果尚未单独确认。触控行停在 `TouchComm start r=ffffffb9 ... n=0`；`ffffffb9` 对应适配层的 `-71`，表示协议校验失败，尚未进入 HID 触点上报。`v` 被摄像头遮住，用户也无法读出。第三行记录 `DSI disabled r=e00002d8`；按用户要求，本轮只处理触控。

对照用户指定的 [data-a-live S3910P 代码](https://github.com/ShueiTsuki/data-a-live/blob/ba094818ed915cd3689937180a6f619c0e9c86ef/wsl/pandora_touch.c)、[OnePlus S3910 HBP 原厂实现](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/tree/6a196f79f77acd55cf302e1696c038e4cad99254/vendor/oplus/kernel/tp/hbp/hbp/chips/synaptics/s3910)，并检查 UniXNU 列表中的 [T733](https://github.com/RigoLigoRLC/unixnu-sm-t733/blob/7ec704db1f60d99ea8606aabada919ed2dcbae1b/package/T733Touch.cpp) 与 [pong](https://github.com/Chengdong-Yu/UniXNU-pong/tree/ab74f075320fe54eee24d5d150386e5b0f0f427f)。T733 使用 FocalTech、pong 使用 Goodix；data-a-live 的 S3910P 协议最接近，但其 SM8850 GPI、电源引脚和 Xiaomi 原始帧矩阵与 13T 不同。

源码中确认两处兼容性缺口：13T 读 SPI 时未像原厂一样同时发送全 `0xff` 字节；协议层只接受 v1 的 `0xa5` 标记，不能处理 v2。实际失败报头尚未取得，因此这两处缺口仍是本次故障的候选原因。新实现修正全双工读法，在通过报头校验后选择 v1/v2；v2 核对 CRC6/CRC16，按芯片公布的上限分片，处理 ACK/RETRY，并在命令重发时保留序列位。原有 LBP 设置、报告格式读回及触点生命周期继续使用 13T 路径。复位后的等待对齐 OnePlus S3910 的 100 ms，命令等待采用最多 300 次、间隔 10 ms 的轮询。未加入其他机型的 GPIO、RPMh/GPI 或触摸矩阵配置。

诊断行下移四个文字行，避开摄像头；触控错误显示 `T<协议版本> <命令> <阶段>`。版本 0 表示尚未识别到有效协议报头；`header/continued` 的 `v` 按小端保存收到的前四字节，其他校验阶段保存失败的长度、状态或数值。主机回归先在旧的实际 `readTouch` 回调上复现缺少 `0xff` 发送数据，再验证修改后通过；v1/v2 报文、固定命令字节、独立 CRC、分片、延迟响应、重试、损坏报文及有界原始帧排空均通过 ASan/UBSan。状态绘制的保护范围、camera 区域保留、显示交接和 panic 保护也通过。完整构建及封装结果见下一节，真机触摸效果仍待验证。

### 第 51 次：S3910 协议修复候选

[第 51 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40351567815) 全部成功。源码固定为设备 `9d9726f53038aa5d090dd13502064de9b4c94128`、主仓库 `e719753b199ef642c591218fb46b0f9f460d3b97`、驱动 `6ac9935624dfeed5106568162dd8c50f79a51c4b`；SM8750 公共包保持 `9e90b16861612c0251c453ccbf6cf10592ea87e2`。18 个组件、格式 2、UFS 和触控协议回归、C/C++ 对象编译、原版及编译后 HID/背光 ABI 检查、完整内核链接和预链接均通过。内核位于 `out/oneplus13t/actions/run-51/kernel/kernel.macho`，127,799,296 字节，SHA-256 为 `dfb1b54c85e853c12db3f4042644629460743076583fdfa47d0178e06e09f96a`；实际内核包含新增协议阶段诊断。

同次 RAM Data UUID 为 `33B58198-95BA-4B5A-A00E-DBAA5C52AFFE`，与内核一致。1 GiB 逻辑 APFS 的打包及完整逻辑哈希通过，独立读回确认五组 Setup 偏好、防自动暗屏、migration、UID/GID 501 和 0600 权限。使用同次内核、信任缓存和 Data，复用未变的 UEFI，执行 `./unixnu payload` 与 `./unixnu bootimg`。

最终镜像为 `out/oneplus13t/boot/stage7-run-51/boot.img`，87,953,408 字节，SHA-256 为 `3c1017d97dfdc3014a3770fa9e1223e98ead65882f47fbaf0b641f8be94b080e`。Android v4、空 ramdisk、内嵌 UEFI 和 160 MiB FAT 回验通过；从 FAT 实际提取的内核、信任缓存、Data、ADT、4 GiB 请求、根 UUID、J120AP/product-id 及四个外设参数均匹配。第 50 版镜像继续保留。

2026-10-27（北京时间），对设备 `3B15BB01BAT00000` 只读核对 `product: sun`、`is-userspace: no` 后执行 `fastboot boot`。发送 85,892 KB 用时 2.025 秒，Booting 用时 0.338 秒，均为 OKAY，总计 2.649 秒；日志为该镜像目录的 `fastboot-boot.log`。没有刷写分区。引导器接受镜像后，触控响应及 `T0/T1/T2` 状态等待用户观察；本次只修正触控兼容性和诊断位置，亮度问题暂未处理。

### 第 51 次真机：首次 SPI 传输超时

用户确认点击仍无反应，状态为 `TOUCH T0 00 header r=ffffff92 v=0 n=0`。`ffffff92` 对应 `-110`；此处 `s3910_start()` 的第一次 `message()` 尚未发送识别命令，4 字节读回调就从 `geni_spi_transfer()` 返回超时。`v` 在调用读回调前清零，传输成功后才写入报头，因此不能把本次 `v=0` 解释为芯片返回全零，也不能据此判定 TouchComm v1/v2。

对照现有 Sheng 探测实现、T733 和 data-a-live：不同板型分别采用保留顶层 IRQ 使能的 SE DMA、FIFO PIO 或 GPI DMA。当前缺少 13T 的 `GENI_IF_DISABLE_RO`、完成状态和 FIFO 现场，尚不能确定应修改哪一条路径。下一候选仅把 `QcomGeniSpi` 已在取消命令前保存的 `status/irq/txfs/rxfs` 连同初始化时的 `firmware/if_disable` 显示为两条 `SPI` 行；失败后继续停止触控并释放触点。保持现有 GPIO、时钟、IRQ 路由和传输模式，避免恢复后的寄存器覆盖故障现场。

主机测试执行实际读写回调，验证超时快照传递、成功时不发布错误、后续传输清除旧快照标记及读参数边界；既有 v1/v2、触点、按键与 GENI 回归通过。显示测试确认新增两行位于摄像头下方，保持图像边界、开关和 panic 保护。完整内核构建与寄存器真机读数待下一轮记录。

### 第 52 次：早期控制台编译检查与修正

[第 52 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40358763110) 通过配置、输入回归及输入对象编译，但在最终 XNU 编译调用早期控制台构建时被现有检查拦截：`BootProgress.o` 新增 `_bzero` 依赖。状态行从三行增至五行后，局部副本由 240 字节变成 400 字节；启用自动栈清零的 ARM64 编译会为该数组生成外部清零调用。该检查限制早期控制台在内核服务可用前调用运行时助手，未因此生成新的可启动内核。

修正把状态行副本改为逐行 80 字节，每次复制仍检查显示交接、busy 与 panic 状态。使用实际函数、ARM64 Apple 目标、自动栈初始化和相同 freestanding 限制，在旧函数上复现 `_bzero`，修改后确认没有 `_bzero/_memset/_memcpy` 调用；ASan/UBSan 显示边界和 panic 保护检查也通过。保留自动初始化及生产依赖检查，等待第 53 次完整构建。

### 第 53 次：SPI 超时现场镜像与临时启动

[第 53 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40361680754) 全部成功，包括修正后的早期控制台运行时依赖检查。源码固定为设备 `c5edbf3617dd5effd63b74f915218539adca1476`、主仓库 `335699bffbe0958f66f316c29dc8db499e7116d3`、驱动 `4f8206071a7188b283846f973a16f0cf0df9b7c2`；SM8750 公共包保持原版本。18 个组件、输入和存储回归、原版及编译后对象 ABI 检查、完整链接与预链接均通过。实际内核含两条新增 SPI 诊断格式，大小 127,799,296 字节，SHA-256 为 `6ed39dd4e001197a1d08ca46d0ca5d38b7c38fec48e4d0b593244c08c8d42b6f`。

同次 RAM Data UUID 为 `A117890E-4D7A-4B21-8D46-CE0494D928B0`，与内核一致；1 GiB 逻辑哈希和打包格式通过，独立 APFS 读回确认五组 Setup 偏好、migration、防自动暗屏、UID/GID 501 与 0600 权限。使用同次内核、信任缓存和 Data，执行 `./unixnu payload`、`./unixnu bootimg`，生成 `out/oneplus13t/boot/stage7-run-53/boot.img`，87,953,408 字节，SHA-256 为 `ca75c2fc6953c92e30eb1897d95589756a85b5ce93666dcd70d62c52abd1149d`。Android v4、空 ramdisk、未变的 UEFI、160 MiB FAT 及其中实际内核、信任缓存、Data、ADT 身份、根 UUID、4 GiB 请求和四个外设参数回验通过。

2026-10-27（北京时间），在用户已恢复 Fastboot 后核对设备 `3B15BB01BAT00000`、`product: sun` 和 `is-userspace: no`，临时启动上述镜像。发送 85,892 KB 用时 2.010 秒，Booting 用时 0.336 秒，均为 OKAY，总计 2.677 秒，未刷写分区；日志保存在该镜像目录的 `fastboot-boot.log`。等待 `TOUCH` 和两行 `SPI` 读数。本版仅补齐失败现场，尚未更改 FIFO/DMA 选择或 IRQ 路由，也未确认触控恢复。


### 第 53 版反馈：FIFO 关闭，接入 SE DMA 候选

用户抄录的现场为：

```text
TOUCH T0 00 header r=ffffff92 v=0 n=0
SPI fw=102 if=1 st=41 irq=0
SPI FIFO tx=0 rx=0
```

触控仍无响应。`if` 的 bit 0 确认 FIFO 接口关闭；`st` 的 bit 0 表示主引擎仍忙。FIFO 状态为空，首次四字节读取没有完成，尚未进入 TouchComm 协议识别。`st=0x41` 不表示 secondary engine 活跃，该位在 bit 12。

当前候选在 FIFO 关闭时使用现有 QcomGeniSpi 的 SE DMA 分支。13T 实际 DTB 给出 QUP stream `0xa3`、apps SMMU `0x15000000/0x100000`；GPI 的 stream 不用于这条路径。驱动分配独立的 4 KiB TX/RX 页，显式维护缓存，并复用现有 SMMU 规划器寻找独占 VA64 bypass bank。UFS 映射保持原样；已有翻译、共享、掩码、重复映射或固件 bank 0 会被拒绝，屏幕显示对应 SMR/S2CR，不扩大固件映射接管范围。

SE 内部状态生成保持开启，ArmCpu 已在 GIC 初始化时屏蔽未使用的 SPI，中断仍未接入处理函数。DMA 失败显示状态及 TX/RX length-in 计数。由于该板的 DMA reset 完成尚未验收，暴露给硬件的 8 KiB 缓冲区保留到重启，避免错误路径释放仍可能被访问的内存。

本地 ASan/UBSan 的协议、实际读写适配器、PIO/SE DMA 模型、两种 SMMU 构建配置及显示/panic 回归通过。完整对象编译和这条 DMA 路径的实机行为尚未验证；触控不能标为可用。


### 第 54 次：SE DMA 候选构建与临时启动

[第 54 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40369222494) 全部成功。源码固定为设备 `fba147283bead8e3e9f7c3ce9edc36f012bb1ec9`、主仓库 `1397e2ddbea6fd052897a92047c8ed56f8afd7f9`、驱动 `26a32f52812c9b4cf76da4a668a68bd0997589d7`、SM8750 公共包 `b6706a5d941808e81851e783de450913f33d5f8a`。18 个组件、配置和生产约束、UFS/触控回归、原版及编译后 HID/背光 ABI、早期控制台运行时检查、完整内核链接和预链接均通过。实际内核含 DMA 与 SMMU 诊断格式，大小 127,799,296 字节，SHA-256 为 `1491d7140e11c84157732bb33b9d4ed9cadf3b0dfe978db7901d3c814988dfc6`。

同次 RAM Data UUID 为 `A2F3B373-709F-4496-991A-9627B4EA1FAA`，与内核一致；完整 1 GiB 逻辑哈希和打包格式通过，独立 APFS 读回确认五组偏好及 UID/GID 501、0600 权限。配套镜像为 `out/oneplus13t/boot/stage7-run-54/boot.img`，87,953,408 字节，SHA-256 为 `04bb97f75226933ff612847ba851b77d807dac27e581e60c6f6b6b4ab4af70dc`。Android v4、空 ramdisk、未变 UEFI、160 MiB FAT 及其中实际内核、信任缓存、Data、ADT 身份、根 UUID、4 GiB 请求和四个外设参数回验通过。第 53 版镜像保留。

用户回复“#54 已连接”后，核对序列号 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no` 和镜像哈希，执行 `fastboot boot`。Sending 用时 2.009 秒、Booting 用时 0.338 秒，均为 OKAY，总计 2.673 秒，未刷写分区。日志位于镜像目录的 `fastboot-boot.log`。等待本版 `TOUCH` 与 `SPI DMA` 或 `SMMU` 读数；这些主机与传输结果尚未证明 DMA 已在手机上完成数据搬运，也未证明触控恢复。


### 第 54 版反馈：全零协议头与成功读取诊断

用户反馈“下面两行没有出现。只有 `TOUCH T0 00 header r=ffffffb9 v=0 n=0`”。依据本版代码，SPI 调用返回成功后，解析器将四个 RX 字节打包到 `v`，随后拒绝全零协议头并返回 `-71`。初始化在 `IOHIDDevice::start` 之前退出。该结果证明软件走过了传输完成分支，仍不能证明有效 S3910 数据或用户态触摸链路已工作。

原诊断只在 SPI 返回错误时显示，所以此次协议层失败没有下方两行。当前候选在首次成功读取时保留 `SPI RX n=... h=... a=.../... rst=...` 和 `SPI dma=... ti=... ri=... st=...`。数值均为十六进制；`h` 为前四字节的小端打包值，`a` 为 ATTN 读取前/后电平，`rst` 为 RESET GPIO IN_OUT 的低两位（输入 bit 0、输出锁存 bit 1），`ti/ri` 为库保存的 TX/RX length-in，`st` 为调用返回后的 GENI 状态。后续协议拒绝保留该现场，传输错误仍显示原有取消前快照。

本轮保留 SE DMA、复位等待和协议判定。实际适配器测试覆盖“SPI 成功但四字节为零，TouchComm 报 -71，现场仍保留”，也覆盖首次快照不被后续成功读取覆盖、短读边界和失败时避免读取恢复后的状态；ASan/UBSan 协议与 PIO/SE DMA 模型、显示/panic 检查通过。完整对象编译和新镜像实测待完成。

### 第 55 次：首次成功读取现场与临时启动

[第 55 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40437346840) 全部成功，用时 23 分 17 秒。源码固定为设备 `664530f8de814569c8255d07b67c7e2f6d6db3bd`、主仓库 `b689e9a53f004f6ff8041f9c27db1b8dd30fca59`、驱动 `339d4dfbe86c6d8bbb3aafd21c9571f269b53001`；SM8750 公共包保持 `b6706a5d941808e81851e783de450913f33d5f8a`。18 个组件、配置和生产约束、输入与存储回归、原版及编译后 HID/背光 ABI、早期控制台运行时检查、完整内核链接和预链接均通过。实际内核包含新增 `SPI RX` 与 `SPI dma` 格式，大小 127,799,296 字节，SHA-256 为 `a5f4a3753d4221cef283146f59c8da6f9079ffa102782852424d7059c0447cf3`。

同次 RAM Data UUID 为 `30B9BBFB-7299-4B88-96FD-1E2CA326728B`，与内核一致；1 GiB 逻辑镜像打包为 1,032,304 字节。完整逻辑哈希和打包格式通过，独立 APFS 读回确认五组 Setup/migration 偏好、防自动暗屏及 UID/GID 501、0600 权限。配套镜像为 `out/oneplus13t/boot/stage7-run-55/boot.img`，87,953,408 字节，SHA-256 为 `8408c6589e697ca0ebaab56b1d7eb199c806f0274d2ef59b2ef49e60b6e8ad21`。Android v4、空 ramdisk、未变 UEFI、160 MiB FAT 及其中实际内核、信任缓存、Data、ADT 身份、根 UUID、4 GiB 请求和四个外设参数回验通过。第 54 版镜像保留。

用户回复“#55 已连接”后，核对序列号 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no` 和镜像哈希，执行 `fastboot boot`。Sending 用时 2.007 秒、Booting 用时 0.338 秒，均为 OKAY，总计 2.716 秒，未刷写分区。日志位于镜像目录的 `fastboot-boot.log`。本版保留既有 SE DMA、复位时序和协议校验；等待 `TOUCH`、`SPI RX` 与 `SPI dma` 的实机读数。传输请求成功不代表有效传感器数据或触控已恢复，亮度工作继续暂缓。

### 第 55 版反馈：DMA 读回全零，继续核对供电与接口

用户确认触摸仍无响应，并提供以下读数；TOUCH 返回值最初转录为 `ffffffb0`，复核后确认为 `ffffffb9`：

```text
TOUCH T0 00 header r=ffffffb9 v=0 n=0
SPI RX n=4 h=00000000 a=0/0 rst=3
SPI dma=1 ti=4 ri=4 st=0
```

`dma=1` 确认选择 SE DMA；TX/RX length-in 均为 4，返回后的 GENI 状态为 0。接收缓冲区在传输前填入 `0x5a`，读回却是四个零字节。这比此前仅看返回码提供了更完整的传输证据，但尚未取得有效 S3910 报头。`a=0/0` 表示 ATTN 在读取前后均为低；`rst=3` 表示 RESET GPIO 输入和输出锁存均为高，不能据此判断触控电源电压。协议仍在初始化阶段拒绝全零报头，尚未进入触摸 HID 上报。

对照原机 live.dtb 和 OnePlus 的 GPIO 复用表，当前 GPIO 48..51 的 SPI 功能、CS0 与 mode 0 一致。原厂 `synaptics_hbp/syna_tcm2_platform_spi.c` 会启用 1.8 V 的 `pm_humu_l4`（`ldob4`）和 3.1 V 的 `pm_humu_l16`（`ldob16`），而当前适配沿用固件留下的供电状态；尚无这两路电源在 XNU 中开启的证据。供电不足仍是待验证假设，不能仅凭全零报头定为根因。下一步只读采集原厂 Android 的电源、GPIO 和 SPI 基线，再决定需要补齐的初始化；本次反馈分析未改动传输模式或放宽协议校验。

### Android 只读基线：供电、正常报头与片选延时

2026-10-27（北京时间），用户恢复 Android 并连接调试后，通过 ADB root 只读采集状态。当前系统是 Android 16，运行自编译 `6.6.118-android15-8-o-g4d611c32bedc-enc3l-4k` 内核，使用 OnePlus 的 `synaptics_tcm_hbp` 驱动。原始记录保存在本地 `sysinfo/touch-baseline-20261027/`。使用已有的 `/dev/scene/debug` 挂载读取 regulator、GPIO、时钟及 SPI IPC 日志；没有挂载新文件系统、改变电源配置、写寄存器、复位设备或发送触控命令。

| 项目 | Android 读数 | 与第 55 版的关系 |
| --- | --- | --- |
| 触控电源 | `pm_humu_l4` 启用、1800000 µV，消费者 `spi0.0-vdd`；`pm_humu_l16` 启用、3100000 µV，消费者 `spi0.0-vcc` | 这是内核的电源状态和请求值，未测量物理电压；XNU 下两路电源状态仍未知 |
| 正常 SPI 数据 | 现有 GPI 日志记录全 `ff` 发送及 `a5 23 ca 05 ...` 接收，总长 1487 字节 | Android 下存在 TouchComm v1 原始帧；第 55 版首个四字节读回仍全零，LBP 与 HID 链路尚未建立 |
| 片选时序 | `cs_clk_delay 50 inter_words_delay 0` | 当前 QcomGeniSpi/PaganiInput 没有显式设置延时寄存器；第 55 版实际保留值未读取 |
| 空闲 GPIO | RESET 161 输出高，ATTN 162 输入高；48..50 输入低、51 输出高，均为 GPIO 功能 | 同时 `a90000.spi` 为 runtime suspended，SPI 引脚处于休眠配置；不能据此判定运行时复用错误 |

启动日志在约 3.77 秒识别到 Application FW、build 4461547、`S3910PA0B0-15.2`，随后安装 TouchComm 驱动。SPI IPC 日志请求 19 MHz，记录时钟选择 7、分频 7；请求频率不等于测得的线速。本次两段实时采样没有捕获到触控事件或 SPI active 窗口，因此上述正常报文来自驱动已保留的日志，不能当作本次手势采样结果。

OnePlus 的 `synaptics_hbp/syna_tcm2_platform_spi.c` 默认向控制器传入片选延时 50、字间延时 0，现场 IPC 记录与此一致。配套 `spi-msm-geni.c` 的非 GPI 配置路径也将两项写入 `SE_SPI_DELAY_COUNTERS`（偏移 `0x278`），片选延时位于 bits 19:10、字间延时位于 bits 9:0；对应寄存器值为 `50 << 10`（`0x0000c800`）。这里的 50 是驱动计数值，尚未据硬件资料换算为时间单位。

这提供了一项可单独验证的初始化缺口。下一候选应在首次传输前显式设置并读回该时序，再观察报头和 ATTN，同时保留对供电状态的排查。由于第 55 版可能继承了固件的寄存器值，当前证据尚不能认定缺少这次写入就是根因。本轮只采集和记录基线，未修改驱动、构建第 56 版或再次启动 XNU；亮度工作继续暂缓。

### 第 56 版候选：显式触控供电与 SPI 时序

重新采集 Android 手势得到 18.793234 秒内的 40 组完整按下/抬起、726 个同步帧和连续 X/Y 坐标；保留的 SPI 日志有 51 条接收记录与手势时间重叠，报头均为 `a5 23 ca 05`。活动期 GPIO/时钟轮询超时，未形成有效快照。只读 `cmd-db` 进一步确认本机资源为小写 `ldob4 → 0x40800`、`ldob16 → 0x41900`，与 live DT 和 regulator 消费者相符。

继续对照 [UniXNU 输入指南](https://unixnu.com/porting/input)、[sheng 的板级探测](https://github.com/UniXNU/UniXNU-sheng/blob/516a780473a2ac59c8b438e132bb60204dda9e22/package/TouchProbe.cpp)、[Pandora 的 S3910 路径](https://github.com/ShueiTsuki/data-a-live/blob/81b71b1bfc7fdbfdd4c33cdc0e79f65f0c438177/wsl/pandora_touch.c) 和 [T733 的 FT8203 驱动](https://github.com/RigoLigoRLC/unixnu-nativefocaltechtouch/blob/556db40af863a4bec5c4bc23a45069757ca1b5d3/Fts8203.c)。最接近的是同为 SM8750/S3910 的 [hummer](https://github.com/2426120557/UniXNU-hummer/blob/55e5c82772e047a776d17a975b9c9cac86f04fe5/GSI-PORT-PLAN.md)：维护者记录从“GPI 完成但全零报头、ATTN 低”到补齐 RPMh 供电后取得有效识别与触摸。其最新仓库状态比 UniXNU 网站摘要更新。这是其他设备的结果；13T 的 SE DMA 数据计数和 Android 资源表仍是本次实现依据。

板级资源名、电压、地址和等待时间保留在设备配置。SM8750 公共层按原厂固定的 command DB 布局检查表边界、唯一资源及 VRM 类型，运行时解析结果必须与本机已采集地址一致。随后仅占用空闲的 apps DRV-2 ACTIVE TCS，按电压、模式、使能顺序请求 VDD 1800 mV，再请求 VCC 3100 mV。各写入须回读一致，三条命令均须确认；两路成功后等待 200 ms，再执行既有复位。没有采用 hummer 的 3104 mV、资源别名猜测、GPI 地址或 SMMU 接管策略。

资源未知、控制槽忙、回读失败或确认超时都会停止初始化。超时保留控制槽并屏蔽该槽 IRQ，避免重用仍可能执行的请求；清理不会撤销共享电源请求。失败时原有两行显示 `PWR a=... hw=... t=...` 和 `PWR st=... c=.../.../...`。完成确认只代表 RPMh 接受请求，不等于测得了物理电压。

SPI 时序显式设置为片选延时 50、字间延时 0，写入及检查 `0x278 = 0xc800`。首次成功读取行增加 `dly`，保留实际读回值。现有 SE DMA、SMMU 边界、TouchComm 校验和 HID 报告继续使用；有效芯片报头取得前不放宽协议判断。

本地 ASan/UBSan 回归覆盖实际供电适配函数、两种 RSC 寄存器布局、资源表损坏与重复项、错误电源映射、控制槽占用、写入失败、确认缺失和超时保留，也覆盖既有协议、触点、按键、PIO/SE DMA 及诊断行/panic 保护。云端完整编译尚待执行，触控修复仍未在 XNU 真机验证。按本轮要求，构建完成后仅下载内核及其配套输入，等待下一步指示。


### 第 56 次：供电与时序候选已构建并下载

[第 56 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40448445357) 全部成功，用时 20 分 13 秒。源码固定为设备 `3a12121d3ef9fdee1636500665c5cbb4baf5b83c`、主仓库 `ca164eb31e1c64e853c596f95f9d871865d60c4c`、驱动 `cab2d4d38910ee289c5da2724ff1146fa807651e`、SM8750 公共包 `a06a0727ac96abcfe8a19dc1599b218c6c703731`。18 个组件的配置及生产约束、外设和存储回归、原版及编译后 HID/背光 ABI、早期控制台检查、完整内核链接和预链接均通过。构建日志中的首次 bootstrap 链接发生在驱动归档生成之前；生成组件后最终链接成功，并输出下述实际内核。

内核已下载到 `out/oneplus13t/actions/run-56/kernel/kernel.macho`，大小 127,799,296 字节，SHA-256 为 `42500cf7b10de6ef3f51c1114de5f31f7652c1697e4844d53d40d77bf0848121`。本地检查确认 ARM64 Mach-O、构建报告与文件哈希、所有来源版本，以及实际二进制中的 `PWR`、`SPI timing` 和新增 `dly` 诊断字符串均符合本轮代码。

配套输入保存在同一 `run-56/` 目录。RAM Data UUID 为 `E9CAF07B-447E-4020-AF28-0E4B3A0B1296`，与内核一致；打包大小 1,032,304 字节，SHA-256 为 `1a5df86ec168ed533a7e1ce24f932f6e5fcfa105ac3413d16568d8da52019419`。打包解码校验和完整 1 GiB 原始镜像哈希通过，生成记录保留跳过 Setup、防自动暗屏和原始权限设置，Data 仍为易失性。

本轮按用户要求停在下载阶段，未组装第 56 版 `boot.img`，未执行 `fastboot boot` 或刷写，也未替换第 55 版启动输入。触控电源请求、有效 S3910 报头及 UI 触摸均待后续真机验证；其他设备的供电修复结果不能代替 13T 实测。亮度工作继续暂缓。


### 第 56 版后续：打包与临时启动

用户随后确认“已经连接 fastboot”，继续进行本轮临时启动。使用第 56 次 Actions 的内核、信任缓存和 RAM Data，通过 `./unixnu payload` 与 `./unixnu bootimg` 生成 `out/oneplus13t/boot/stage7-run-56/boot.img`，共 87,953,408 字节，SHA-256 为 `66aebc977d9558905f25851b8753e06556bb64f29df25a8d5feab3e970e3b5fd`。Android v4、空 ramdisk、未变 UEFI、160 MiB FAT 及其实际内核、Data、信任缓存、ADT 身份、根 UUID、4 GiB 内存请求和四个外设参数回验通过。第 55 版镜像保留。

启动前再次核对序列号 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no` 和镜像哈希，执行 `fastboot boot`。Sending 用时 2.009 秒、Booting 用时 0.336 秒，均为 OKAY，总计 2.683 秒，未刷写分区。日志位于镜像目录的 `fastboot-boot.log`。请求成功尚不能证明进入系统或触控恢复；等待 `TOUCH` 与 `SPI RX` / `SPI dma ... dly=...`，或供电失败时的两行 `PWR` 读数。亮度工作继续暂缓。


### 第 56 版反馈：有效触点与 HID 接收成功，界面仍无响应

用户报告触摸时 `TOUCH HID report` 的计数增加，观察到 `r=0`、`n=430`；手指按住时 `v` 非零，松开回到 0。下方两行保持为：

```text
SPI RX n=4 h=001c10a5 a=0/0 rst=3
SPI dma=1 ti=4 ri=4 st=0 dly=c800
```

`h` 按小端展开为 `a5 10 1c 00`，是长度 28 的 TouchComm v1 identification 报头，已不再是第 55 版的全零返回。`dly=c800` 与片选计数 50、字间计数 0 一致。两行 SPI 只保存首次成功读取，因此不随后续触摸变化，`a=0/0` 也不是当前 ATTN 实时状态。驱动进入 HID 上报阶段，意味着当前代码已走过两路 RPMh 请求确认、协议初始化和报告配置检查；这仍不等于测量了物理电压，也不能分别判定供电与时序改动各自的作用。

`v` 是活动触点 ID 的位掩码，不是坐标；`n` 是 `handleReport()` 返回成功的累计次数。`r=0` 证明原版内核 HID 接口接受了报告，尚不能证明下游 `IOHIDEventDriver` 已绑定、产生了 digitizer 事件或 backboardd 收到了事件。用户进一步确认底部上滑、顶部下滑均不带动界面；长按电源打开关机界面后，点“取消”同样没有响应，因此不能仅归因于边缘手势。

静态核对当前 `Reports.h`、`PaganiInput.cpp` 和固定的 21H461 原版内核：触摸描述符首个 Application 是 Keyboard（Usage Page 1 / Usage 6）；原版 `IOHIDEventDriver` 提供通用键盘匹配项，没有适配该设备的 SPI Touch Screen 匹配项。当前 `send()` 只观察 `handleReport()` 返回值，没有检查下游事件驱动或事件分发计数。触屏身份与匹配是优先排查点，坐标、释放事件和上层接收仍需分层观测，尚未确认唯一根因。

[官方 HID 参考](https://github.com/UniXNU/ShengHidInput/blob/5f3a37cec0c3fc4234b10726b25489a55f0d77ef/NativeHidInput.cpp) 还保留了屏幕边缘事件标记：其记录说明仅有普通 HID 触点时，Home 等系统手势可能被拒绝。当前 13T 尚未接入这部分逻辑，但普通“取消”也无响应，不能把缺少边缘标记作为完整解释。下一候选应优先确认触屏身份和事件驱动绑定，观测实际分发计数及 X/Y，再验证边缘手势；本次反馈分析没有修改运行时代码或重新启动手机。


### 下一候选：按输入指南修正触屏身份与事件链路

按用户指定的[触控与按键适配指南](https://unixnu.com/zh/porting/input)逐项核对。第 56 版已取得有效 S3910 identification、LBP 配置回验和按下/抬起触点，故保留其板级供电、SPI 时序、SE DMA、TouchComm 协议和同一帧触点快照；没有把 Novatek 专用固件与矩阵处理移植到 S3910。当前缺口集中在指南第 3 节的 HID 发布，以及触屏身份、上层事件和边缘手势验证。

触控描述符现在只包含 Digitizer / Touch Screen（13/4），按键继续使用自己的描述符。新增匹配项同时限定 `Product=Pagani S3910`、`Transport=SPI` 和 Usage 13/4，绑定原版 `IOHIDEventDriver`，并在初始化时提供 Built-In、DisplayIntegrated 和 DigitizerCollectionDispatch。发送报告前检查实际绑定、PrimaryUsage 和 collectionDispatch；等待或不匹配时显示 `HID wait` / `HID bind`，不会继续累加成功报告数。

依照指南要求，对固定 21H461 kernelcache 核验所用方法与对象布局。实际事件驱动表为 220 项，事件表为 37 项；构建检查构造函数写入的表指针、dispatchEvent 参数与原版基类转发、事件类型/整数/定点访问方法，以及 children 的偏移 24。运行时只接受这些已核验的原版表。分发包装仅用于本触屏实例，保留完整表及前缀，最终调用原版实现；不改变其他驱动或原版可执行字节。

采用[指南固定的 HID 参考](https://github.com/UniXNU/ShengHidInput/blob/5f3a37cec0c3fc4234b10726b25489a55f0d77ef/NativeHidInput.cpp)中的边缘标记语义：接触从边缘开始时保留 `0x800`，直到抬起报告；从中间移向边缘不改成边缘起始手势。初始边缘带为 48 个 framebuffer 像素，按实际 console 宽高归一化，仍需真机校准。原有 0..32767 坐标缩放保持不变，不在无坐标证据时翻转轴。

成功解析触点后，原来的两行 SPI 现场改为：

```text
HID b=... use=.../... ev=.../... e=...
XY in=.../... out=.../... mask=...
```

`b` 的五个位分别表示找到事件驱动、表符合选定 ABI、Usage 为 13/4、集成与 collectionDispatch 属性符合要求、包装已安装；完整为 `1f`。`use` 应为 `d/4`；`ev` 是分发调用数/数字化仪集合数，`e` 是从边缘开始的接触数，这三个计数使用十进制。其他字段为十六进制。`in` 保留首个活动触点的 0..7fff 坐标，`out` 保留事件中首个活动触点的 0..10000 定点坐标，松手后仍可读取；`mask` 是最后集合事件的掩码。协议或 SPI 失败仍保留原有错误现场。事件分发计数尚不能证明 backboardd 和 UI 接收成功。

本地测试覆盖独立触屏描述符、限定匹配 XML、边缘起始/移动/释放/ID 复用与越界、既有单点/多点和释放报告、协议与 DMA、供电故障路径，以及诊断格式和 panic 后冻结。原版 HID/背光及新增事件 ABI 检查通过。完整编译与实机坐标、普通点击和系统手势仍待验证；按本轮授权推送并进行 Actions 编译，下载完成后停止，不刷写或临时启动。


### 第 57 版：HID 身份与事件链路候选构建完成

[第 57 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40461298553) 全部成功，用时 17 分 11 秒。源码固定为设备 `ad6ed2d5dcb0a12e7d0b24108440b265df33a477`、主仓库 `5ae8fe409a55c30785413b0ea862aa17e3d52114`、驱动 `6038f39a55dc0fe565f8f13def73fd2d7d71afb5`、SM8750 公共库 `a06a0727ac96abcfe8a19dc1599b218c6c703731`。18 个组件的配置约束、主机回归、原版与编译对象 ABI 检查、完整内核链接和预链接均通过；产物日志确认实际编译了 PaganiInput、PaganiPanel、S3910 和 GENI SPI。新增事件代码有三处整数转无符号的编译提示；触点 ID 随后接受范围检查，掩码按位处理，构建未报错。

内核及配套信任缓存、RAM Data 已下载到 `out/oneplus13t/actions/run-57/`。`kernel/kernel.macho` 为 127,803,392 字节，SHA-256 为 `42dd53a4341d47ac5da894ae4ad1df02f7f5e5b5d7de5ee3b58ed07f0b744a87`。本地核对实际 Mach-O、构建报告、18 个组件和四个仓库版本、新增 `HID` / `XY` / `HID wait` / `HID bind` 字符串，以及配套 Data 的打包解码、完整原始哈希和内核内 UUID，均通过。该 Data UUID 为 `ADDC2464-BA09-47F6-B71E-EA117F2C0F73`，仍为非持久化、跳过 Setup 且关闭自动变暗的 RAM seed。

本轮按用户要求止于编译与下载：没有组装第 57 版启动镜像，没有执行 fastboot boot 或刷写，现有第 56 版启动配置保留。新匹配项能否在真机绑定、实际分发计数与坐标、普通点击和系统边缘手势，均需后续单独启动验证；编译成功不能作为触摸已恢复的证据。


### 第 57 版后续：配套镜像与临时启动

用户确认手机已连接 fastboot，要求准备 boot.img 并测试。沿用已有临时加载方式，将第 57 次 Actions 的内核、信任缓存和 RAM Data 经 `./unixnu payload`、`./unixnu bootimg` 组装为 `out/oneplus13t/boot/stage7-run-57/boot.img`。镜像共 87,957,504 字节，SHA-256 为 `33ad1883076f25b944ccde4fd89776e28c9576589eb0cc6fb8e6df10aeee8b55`。组装前检查打包脚本和 DarwinBoot 相对已验证版本无变化；回验确认 Android v4、空 ramdisk、未变的 3 MiB UEFI、160 MiB FAT、实际内核/信任缓存/Data、ADT 身份、根 UUID、4 GiB 内存请求和四个外设参数均匹配。第 56 版镜像保留。

启动前确认设备序列号 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no` 及镜像哈希。执行 `fastboot boot`，Sending 用时 2.003 秒、Booting 用时 0.336 秒，均为 OKAY，总计 2.706 秒；日志为镜像目录内的 `fastboot-boot.log`。没有刷写分区。Fastboot 接受镜像尚不能确认已进入系统或触摸恢复，已请求用户反馈锁屏、普通点击和上下滑动，并抄录 `TOUCH`、`HID`、`XY`，或失败时的 SPI/PWR 现场。


### 第 57 版反馈：用户确认触摸可用

在上述第 57 版临时启动后，用户明确反馈“触摸可以了”。将该镜像记录为基本触摸响应已获真机确认；设备、源码版本、镜像哈希和启动日志均对应上一节的同一次测试。第 56 版只能观察到 HID 接口接受报告，第 57 版进一步获得了触摸可用的用户反馈。

用户尚未提供 `HID` / `XY` 读数，也未逐项报告多指、全屏坐标校准、边缘系统手势、休眠唤醒或长时间使用结果，因此这些项目继续保留为待验证。第 57 版同时调整了触屏身份、事件匹配和边缘处理，本轮结果尚未分离各项改动的贡献。此次只更新实测记录，没有修改运行时代码或再次操作手机。


## 八核候选与可分配内存检查（2026-10-27）

第 57 版的实际启动镜像仅向 XNU 提供 CPU0，启动参数为 `cpus=1`，DarwinBoot 请求并交付的窗口为 4 GiB。用户已确认基本触摸可用，同时反馈系统明显卡顿。当前仍采用 CPU 复制呈现，八核启用后的流畅度需要实测；没有 GPU 加速或 CPU 频率测量结果。

本轮按照 Android `sysinfo/live.dtb` 的硬件信息启用 `0, 0x100, 0x200, 0x300, 0x400, 0x500, 0x10000, 0x10100` 八个 affinity，PSCI 使用 SMC。六核位于 Aff2=0，两颗 Prime 位于 Aff2=1；XNU 的核内编号取 Aff1，集群编号取 Aff2。SoC 补丁把容量改为 8 CPU / 2 cluster，保留 CPU 查询和副核复位匹配中的 Aff2。ArmCpu 的实际 MPIDR 检查也保留完整 affinity，GIC 远端 redistributor 准备和每核首次自 IPI 均启用。副核开启 MMU 后直接安装正常异常向量，避免进入启动阶段的致命异常处理表。

`pagani-peripheral-status=1` 已从默认参数移除，触摸传输、HID 绑定和坐标处理保持第 57 版实现。八核验证使用 `pagani-platform-status=1`：`CPU reg` 是内核登记数量，`online` 是可用处理器数量，`T` 和 `I` 是曾收到定时器和 IPI 的逻辑核位图，八核覆盖应为 `ff`。位图只证明每核曾收到中断，持续运行仍需观察在线数量和系统交互。第二行显示 `gPhysSize`、空闲及 memorystatus available 的 MiB；这些含义不同，不能把空闲值当作总可用物理内存。控制台在 VM 就绪后启用跨核互斥，普通诊断遇到占用时跳过；panic 保留第一个 CPU 的报告，不等待可能已停止的锁持有者。

原厂 DT 记录的 DDR 区段合计 12 GiB：`0x80000000 + 2 GiB`、`0x880000000 + 4 GiB`、`0x980000000 + 6 GiB`。低位 2 GiB 与高位区域之间有空洞，后两个 4 GiB、6 GiB DDR 区段彼此相邻。进一步合并原厂 `/memory/reg` 中相邻的有效区间，可得到 `0x8c0000000`–`0xb00000000` 的连续 9 GiB；这是 Android 快照中的 RAM 范围，不能替代 UEFI 当次空闲图。当前 XNU 的 `boot_args` 和 pmap 启动路径管理单个连续窗口，不能把 `owned_memory_size` 直接写成 12 GiB。

较小的扩容试验是把设备配置的 `payload.adt.owned_memory_size` 从 `0x100000000` 改为 `0x140000000`（5 GiB），重新生成 ADT、载荷与启动镜像。DarwinBoot 已允许 256 MiB–8 GiB、2 MiB 步长的请求，且只在 UEFI 实际报告的连续 ConventionalMemory 中分配；申请失败会停止加载，不会把保留内存冒充可用内存。较高的 6 GiB DDR 区段可能容纳 5 GiB，但本轮没有新的 UEFI 空闲图，尚不能保证。若实际 UEFI 图也保留足够大的连续空闲区，后续可评估 6–8 GiB，并同步核对 DTS/ADT 的 DRAM 声明；当前加载器的大小校验上限为 8 GiB，不能仅凭 Android 的 9 GiB 区间直接提高申请值。要跨区段接近整机 12 GiB，需要修改加载器交付、XNU 内存段与 pmap 初始化，并重新核对 DMA 地址范围，超出一次配置扩容的范围。

本候选先保留 4 GiB，单独验证八核。RAM Data 的 1 GiB 是稀疏磁盘逻辑容量，按实际写入分配页面，不能固定从 4 GiB 中扣除整整 1 GiB。完整补丁链应用、18 个组件及八核 ADT/实际 XNU 查询宏回归、控制台边界和多核故障保留测试、21 段 ARM64 汇编检查、8 项内核源码回归及外设回归均已通过；第 59 版完整构建结果见下文，八核真机结果尚未取得。第 57 版镜像继续保留，未进行本候选的临时启动或分区刷写。


第 58 次云端构建（[40479677153](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40479677153)，设备源码 `2536969`）通过配置与生产回归，随后在 bootstrap 的 `start.s` 汇编失败：`HAS_CLUSTER=1` 激活了 `HAS_CLUSTER && !NO_CPU_OVRD` 分支，引用 SM8750 不具备的 Apple `CPU_OVRD` 及其位定义。日志保存在 `out/oneplus13t/actions/run-58/logs/kernel-bootstrap.log`，该轮没有生成可交付内核。后续 corecrypto 的缺失符号提示是此汇编失败的结果。

修正为 SoC 配置显式设置 `NO_CPU_OVRD=1`，保留八核与两个集群。新增回归从实际已打补丁的 `start.s` 提取复位与恢复片段，包含当前 BCM2837 配置头，再用 ARM64 Mach-O 汇编器编译；修正前复现同样三条错误，修正后通过。完整补丁链、18 个组件和八核 ADT/CPU 查询回归重新通过，下一次完整编译尚待完成。


第 59 次构建（[40483050380](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40483050380)）已于 2026-10-27 通过全部步骤，耗时 21 分 38 秒。源码固定为设备 `859dbce`、主仓库 `13cc99b`、驱动 `3ba7f19`、SoC `76fb502`。完整补丁链、18 个组件契约、新增的实际启动汇编回归、内核与外设回归、生产对象及 ABI 检查、最终链接和预链接均通过。

产物已下载到 `out/oneplus13t/actions/run-59/`：

- `kernel/kernel.macho`：127,803,392 字节，SHA-256 `2f501babd1daf3a60700588d21b1ff90394d471fd82751158c726ebaf1033400`。
- 配套 RAM Data UUID：`2B2FB879-4530-4537-8CBD-50692F3F0CA0`，已确认嵌入本轮内核。`ram-data/data.dbrdisk` 为 1,032,304 字节，SHA-256 `11d90e3c3421bb12318c8978c5dc5c1fb25e8a7c98a5f86ae25d46778ac0eeab`；解包后的数据与完整原始 APFS 数据哈希匹配。
- `status.json` 的 18 个组件、四个源码版本、`cpus=8`、SMP/GIC/自 IPI 参数、平台状态开关及 4 GiB 窗口均与配置一致。默认参数没有触摸状态显示开关，内核已包含 CPU/RAM 两行格式。

本轮仅编译、下载和校验，未组装第 59 版 `boot.img`，未临时启动或刷写分区。第 57 版实测镜像及其配套内核、trust cache、RAM Data 继续保留。后续获准启动时须使用同一第 59 版内核与配套输入，确认 `reg=8`、`online=8`、`T=ff`、`I=ff` 并观察持续交互；这些运行结果目前尚未取得。内存申请仍为 4 GiB，5 GiB 或更大窗口尚未在 UEFI/XNU 中实测。


## 第 59 版八核候选临时启动（2026-10-27）

用户确认 fastboot 已连接并授权测试。使用第 59 次 Actions 的内核、信任缓存和 RAM Data 执行 `./unixnu payload`、`./unixnu bootimg`，得到 `out/oneplus13t/boot/stage7-run-59/boot.img`：87,957,504 字节，SHA-256 `a58808d933c713e5a32c068f36791d09d2917d2216c7b788250a5a8bafcca349`。第 57 版镜像保留。

回验确认 Android v4、空 ramdisk、与第 57 版相同的 3 MiB UEFI、160 MiB 内嵌 FAT，以及 FAT 内实际内核、trust cache、RAM Data 与第 59 次构建完全匹配。实际 ADT 含八个预期 CPU affinity、正确的 running/waiting 状态、19.2 MHz timebase 与 PSCI SMC；启动参数含 `cpus=8`、SMP/GIC/自 IPI 和平台状态开关，默认没有触摸日志开关。内存窗口仍为 4 GiB。

启动前确认目标序列号 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no`，再次确认镜像哈希后执行 `fastboot boot`。Sending 用时 2.008 秒、Booting 用时 0.336 秒，均为 OKAY，总计 2.680 秒；日志为镜像目录下的 `fastboot-boot.log`。没有刷写任何分区。Fastboot 接受镜像只证明临时加载请求成功；是否进入系统、触摸表现、CPU 在线数量、每核定时器/IPI 及 RAM 实际读数仍待用户反馈。


## 第 59 版实测 panic 与 CPU 调用栈诊断（2026-10-27）

临时启动后，用户报告 kernel panic 并提供照片。屏幕显示 MPIDR `0x0000000080000200`、锁地址 `0xfffffff00c0a9a00`，消息为 `Ticket lock ... is unexpectedly owned by thread ... @lock_ticket.c:143`。最后记录的阶段是 `stage7: IOHIDEventDriver matching`，该阶段文字不等同于故障调用方。

用本次下载内核的符号表核对，锁地址为 `_pset0 + 0x100`，对应调度器的 `sched_lock`。源码检查条件是当前线程的 compact thread ID 与锁记录的 owner 相等；消息中的 thread 指针指向当前线程。现有照片没有调用栈或两个 ID 的实际值，因此只能确认锁所有权断言触发，尚不能区分递归加锁、线程身份或状态损坏。IRQ/FIQ 屏蔽源码同时覆盖两类中断，未找到漏屏蔽证据。

重新读取 [Hummer 仓库 CPU 记录](https://github.com/2426120557/UniXNU-hummer/blob/25da260cd970459dab36257d7d776130ecbd106b/GSI-PORT-PLAN.md) 及其内核补丁。该版本记录六核 `processor_count=6`、`avail=6`，依赖 SMP 开关、启动核预先准备目标 GICR，以及副核 MMU 启用后切换正常异常向量。第 59 版已具备这些机制；参考记录明确没有完成 Aff2 Prime 核适配，也没有这次 ticket-lock panic 的修复。

设备补丁 `ticket-lock-diagnostics.patch` 仅扩展这条失败路径：保留原有断言，附加当前/持锁 compact ID、ticket 原始值，以及 XNU 自带有栈边界检查的 `backtrace()` 返回的最多八个地址和截断标志。未填充的地址置零；正常锁操作和八核启动参数不变。源码回归执行实际新增函数，覆盖 0–8 个返回地址、格式和锁状态保持。下一次测试需取得完整 `ctid/owner/tickets` 和 `BT 0–7`，再针对具体调用路径修复。

本轮继续保留 4 GiB 窗口、第 57 版触摸基线和已有启动镜像。第 60 版 CPU 诊断内核的完整构建与下载已通过，结果见下文；尚未再次启动手机或刷写分区。


## 第 60 版 CPU 诊断内核构建结果（2026-10-27）

[第 60 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40499765573) 全部步骤通过，耗时 11 分 49 秒。设备源码为 `faa6aa2cbd8d0a005f85cb2ad6749c769df6e586`，主仓库 `13cc99ba1865242880def2a30ac45f4d8f86414c`、驱动 `3ba7f19c70da0bddb2623936d8dddc72d900aaee`、SoC `76fb502dd2be1dcba6c5338eefd9cafcfdc76371`。完整补丁链、18 个组件契约、九项源码内核回归、外设及控制台回归、生产对象/ABI 检查、最终链接与预链接均通过。

下载目录为 `out/oneplus13t/actions/run-60/`。`kernel/kernel.macho` 大小为 127,803,392 字节，SHA-256 `422074400f8eff7b9be51dfec3e895a207f304deb678ba527dcaf23da2eeea35`。配套 RAM Data UUID 为 `E81D6D67-C2F6-4CAC-9FF9-100EDFF76900`，已核对其嵌入内核；压缩 Data 与完整原始 APFS 数据一致。实际内核含新增 `cpu/ctid/owner/tickets`、`BT count/flags` 和八个返回地址格式，构建记录明确包含 `ticket-lock-diagnostics.patch`，源码版本和八核/4 GiB 启动策略一致。

本地额外使用实际 panic 渲染器，以 1216×2640 分辨率、八条历史阶段和异常字段验证完整八层调用栈可见，ASan/UBSan 检查通过。此项是主机渲染检查，尚未取得手机上的新调用栈。

本轮仅准备诊断内核和配套输入，未组装第 60 版启动镜像，未启动手机或刷写分区。第 59 版的调度器锁 panic 尚未修复。下一次获准临时启动后，应记录完整 `cpu/ctid/owner/tickets` 与 `BT 0–7`，使用第 60 版自己的符号表定位调用路径。


## 第 60 版诊断镜像临时启动（2026-10-27）

用户确认 fastboot 已连接并允许测试。使用第 60 次构建的内核、信任缓存和 RAM Data 执行 `./unixnu payload`、`./unixnu bootimg`。镜像为 `out/oneplus13t/boot/stage7-run-60/boot.img`，87,957,504 字节，SHA-256 `fddce67146aca4ce607975264689f3cac014f712f7409c00d5f4de923315b4bf`。第 57 版触摸基线和第 59 版故障镜像保留。

回验确认 Android v4、空 ramdisk、与既有镜像相同的 3 MiB UEFI、160 MiB FAT，以及实际内核、trust cache 和 RAM Data 与第 60 次构建匹配；Data UUID 为 `E81D6D67-C2F6-4CAC-9FF9-100EDFF76900`。实际 ADT 保留八个 affinity、19.2 MHz timebase、PSCI SMC 和 4 GiB 窗口，内核含新增 ticket-lock 调用栈格式，启动参数仍启用 SMP/远端 GICR/自 IPI 和 CPU/RAM 两行状态。

启动前通过 fastboot 只读确认序列号 `3B15BB01BAT00000`、`product: sun` 和 `is-userspace: no`。再次校验镜像哈希后执行 `fastboot boot`，Sending 1.984 秒、Booting 0.336 秒，均返回 OKAY，总计 2.659 秒；日志为镜像目录中的 `fastboot-boot.log`。未刷写分区。该结果仅确认镜像临时加载请求成功，系统启动、八核在线状态和新 panic 的调用栈仍待用户观察。


## 第 60 版调用栈与 Clutch 调度集合修复（2026-10-27）

用户在第 60 版临时启动后再次报告 panic，并提供完整诊断照片。实际值为逻辑 CPU `2`、MPIDR `0x80000200`、`ctid=f1d34`、`owner=f1d34`、`tickets=b0ae0144`，锁仍为 `0xfffffff00c0a9a00`（`_pset0 + 0x100`）。使用第 60 版自身内核的符号表和调用指令，八个返回地址对应如下：

| 帧 | 返回地址 | 函数及偏移 |
| --- | --- | --- |
| 0 | `0xfffffff00bfaca94` | `__lck_ticket_owned_panic + 0x48` |
| 1 | `0xfffffff00b899450` | `lck_ticket_contended + 0xb0` |
| 2 | `0xfffffff00b8b0bec` | `thread_select + 0x84c` |
| 3 | `0xfffffff00b8b02ec` | `thread_block_reason + 0xe8` |
| 4 | `0xfffffff00b8d2990` | `thread_terminate_self + 0x3c4` |
| 5 | `0xfffffff00b8d6fa4` | `thread_apc_ast + 0x64` |
| 6 | `0xfffffff00bfb6564` | `thread_terminate.cold.2 + 0x24` |
| 7 | `0xfffffff00b8d6f14` | `thread_terminate + 0x58` |

`thread_select()` 的返回位置正是跨调度集合取任务后的 `pset_lock()`。其调用约定要求 `steal_thread()` 释放原集合锁，再由调用方重新获取。但所选 Clutch 的 `sched_clutch_steal_thread()` 是单集群空实现，只返回 `THREAD_NULL`，没有释放锁。Clutch 的表项同时声明 `multiple_psets_enabled=TRUE`；Prime 硬件集群登记成第二个 pset 后，节点位图有两位，`sched_steal_thread_enabled()` 开始返回真。当前线程因而再次获取自己持有的锁，与照片中的 ID、锁地址和调用位置一致。实际第 60 版 Mach-O 中的 Clutch 函数指针也指向这两个函数。最后的 HID matching 阶段只是最近进度记录。

SoC 的 `sm8750-smp.patch` 将 Clutch 的 `multiple_psets_enabled` 设为 `FALSE`。XNU 现有 `pset_create()` 据此返回启动核所在集合，所有八核共用运行队列；八个 affinity、Aff1 核编号、Aff2 集群编号、8 CPU / 2 hardware cluster 容量、PSCI 与 GIC 路径全部保留。集群和容量感知调度需要后续单独适配 Edge。内存继续为 4 GiB，锁断言和第 60 版调用栈诊断均保留。

`test-format2.py` 从实际选定的 XNU 源码提取 `pset_create()`、steal 启用判断和 Clutch steal 函数，用第二个硬件集群触发调用约定回归。旧策略复现同一线程二次加锁断言；新策略通过，并确认没有分配第二个 pset、Prime 返回 `pset0` 且节点位图仍为 1。完整补丁链、18 个组件、八核 ADT、实际复位/恢复汇编和九项内核源码回归通过。第 61 次完整构建尚待完成；这些主机证据尚不能证明八核真机稳定。未再次启动手机或刷写分区。


第 61 次构建（[40505475023](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40505475023)，设备源码 `0922d28`）在新增主机回归的编译阶段停止：macOS SDK 已定义 `__unused`，测试再次定义导致 `-Werror,-Wmacro-redefined`。完整补丁链已经应用，尚未开始内核编译，也没有本轮可用内核。测试现以 `#ifndef __unused` 保留系统定义；SoC 的实际调度策略补丁不变。下一次完整构建继续验证同一八核修复。


## 第 62 版八核共享调度集合构建结果（2026-10-27）

[第 62 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40505777459) 全部步骤通过，耗时 21 分 29 秒。设备源码 `c87bced3d8fba74f11c9f91ed6494fb741f29f90`、主仓库 `d967069e51b2c086d7eec496fa2e001b8ab8cc21`、驱动 `3ba7f19c70da0bddb2623936d8dddc72d900aaee`、SoC `37ccfbe5870fc079a4362d1972afba8cd6efb589`。macOS 上的实际 Clutch/pset 回归、完整补丁链、18 个组件契约、九项内核源码检查、现有外设与控制台回归、原始及编译对象 ABI 检查、最终链接和预链接均通过。

下载目录为 `out/oneplus13t/actions/run-62/`。内核 `kernel/kernel.macho` 为 127,803,392 字节，SHA-256 `671d5cc0c9b60b594b481914d3a5874d88e78ebac906834e78577618cfe6629e`。配套 RAM Data UUID 为 `9E72E6D9-AC74-428E-A275-E8A25FD3264C`，已核对其嵌入本轮内核；压缩 Data 和完整原始 APFS 数据一致，源码版本、八核参数、平台状态开关及 4 GiB 窗口全部匹配。

二进制检查使用实际 Mach-O 的符号表、段映射和 XNU 调度表布局读取 Clutch 策略。第 60 版的 `multiple_psets_enabled` 为 1，第 62 版为 0，steal 启用判断与 Clutch 回调地址仍对应预期函数。因此单集合修复已经进入最终内核。断言与八层调用栈诊断均保留，若出现其他 panic 仍可继续定位。

这轮完成源码修复、完整编译及产物验证。未组装或临时启动第 62 版 `boot.img`，未刷写分区；原第 57、59、60 版镜像和当前第 60 版启动输入继续保留。下一次获准临时启动需使用同一第 62 版内核、trust cache 和 RAM Data，确认 `reg=8`、`online=8`、`T=ff`、`I=ff`，并观察持续系统交互。单一调度集合保留八核与真实硬件集群，集群容量感知调度及更大内存窗口仍未验证。


## 第 62 版八核调度修复镜像临时启动（2026-10-27）

用户确认 fastboot 已连接并允许测试。用第 62 次构建的内核、信任缓存和 RAM Data 执行 `./unixnu payload`、`./unixnu bootimg`，生成 `out/oneplus13t/boot/stage7-run-62/boot.img`：87,957,504 字节，SHA-256 `d15c0f5fca06ad13047e653aeaa778b1d3b5c6610448113143d5aa6ab7f1bd2b`。旧版镜像继续保留。

回验确认 Android v4、空 ramdisk、与既有镜像相同的 3 MiB UEFI、160 MiB FAT，以及 FAT 内实际内核、trust cache、RAM Data 与第 62 次构建匹配。Data UUID 为 `9E72E6D9-AC74-428E-A275-E8A25FD3264C`。实际 ADT 保留全部八个 affinity、正确的 running/waiting 状态、19.2 MHz timebase、PSCI SMC 和 4 GiB 窗口；启动参数保留 SMP、远端 GICR、自 IPI 及 CPU/RAM 两行状态，触摸日志默认关闭。内核哈希与此前验证过的 Clutch 单集合修复产物一致。

启动前只读确认序列号 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no`。再次确认镜像哈希后执行 `fastboot boot`，Sending 用时 2.020 秒、Booting 用时 0.337 秒，均返回 OKAY，总计 2.671 秒。日志为镜像目录中的 `fastboot-boot.log`。未刷写任何分区。

这证明临时加载请求成功。尚待用户反馈是否进入系统、`reg/online/T/I` 的实际值、触摸及持续交互表现；不能据 fastboot 返回值宣称八核稳定。若再次 panic，应使用本轮第 62 版内核符号表分析新的完整调用栈。


## 第 62 版显示超时与 slot 345 修复候选（2026-10-27）

用户报告再次 panic，并确认照片文字为 `display slot 345 object 0xfffffff9e67f9000 caller -0xfffffff00578c1cc @Stage7Probe.cpp:78`。屏幕保护入口为 `SM8750 unsupported display slot`；此处保留用户抄写的 caller 前导符号，实际地址按 `0xfffffff00578c1cc` 分析。未取得 `reg/online/T/I` 数值，不能据这次运行确认八核全部在线或调度长期稳定。

固定 21H461 原版二进制在 `0xfffffff00578c1c8` 调用 vtable slot 345，返回地址与照片一致。它位于 `swap_wait_gated` 的 `CommandWake didn't happen even after 5 seconds` 超时分支，返回值按布尔位打印为 `TimingEnable`。另外两处调用也只传入 self 并检查返回值 bit 0。因此该 guard 解释了直接 panic，但此前已经有一次交换未在五秒内结束。

源码中存在能使交换失去后续处理的 SMP 分支：`BootProgress` 的普通日志使用 try-lock；`boot_progress_display_handoff()` 也复用此入口，遇到另一 CPU 正在写控制台便返回失败。显示 `kickOnce()` 随即退出，没有安排重试，软件刷新定时器也不会重新处理这次交换。确定性测试在一次争锁失败后模拟另一 CPU 立即释放锁，旧代码仍然返回失败并触发断言。修复后接管等待当前有界写入结束；检测到 panic 则立即退出，避免等待已停止的控制台持有者。普通日志仍保持非阻塞。

slot 345 改为已核准的 `bool isTimingEnabled()`，返回主显示、GOP 映射及本驱动逻辑电源状态的组合。主仓构建脚本核对三处原版调用、布尔结果和超时字符串，并继续验证完整 358 项 vtable；未伪造面板硬件时序、硬件 vblank 或交换完成。现有主机显示测试覆盖主显示、映射及开关状态；控制台回归覆盖争锁接管成功、panic 时立即失败及原有显示边界，ASan/UBSan 通过。

这些证据确认了直接 panic 的接口和一个可复现的丢交换机制；照片没有记录争锁事件，尚不能认定它是这次真机超时的唯一原因。候选保留第 62 版 Clutch 单集合、全部八个 CPU affinity、4 GiB 内存及现有触摸实现。完整补丁链、18 个组件契约、八核 ADT、实际复位/恢复汇编及共享 Clutch 调度集合回归通过。完整云端编译及新的真机结果尚待取得，本轮未再次启动手机或刷写分区。


## 第 63 版显示接管修复构建结果（2026-10-27）

[第 63 次 Actions](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/40520726310) 全部步骤通过，耗时 17 分 0 秒。设备源码 `3c39bafed673ce1233f533e5b8193a1436d894a3`、主仓库 `52560be15a7fde394dfd226f7fc3c98ba8de9bf6`、驱动 `14f50fce9778a8bb19ec6b0b7dc199863526c996`、SoC `37ccfbe5870fc079a4362d1972afba8cd6efb589`。macOS 主机回归、18 个组件契约、原始及编译对象 ABI 检查、完整内核链接和预链接均通过。

下载目录为 `out/oneplus13t/actions/run-63/`。内核 `kernel/kernel.macho` 为 127,803,392 字节，SHA-256 `076c87c95bf3a1496722f4bddf7538b4be336cc80908e4ef3a15eeb4b0f64540`，配套 RAM Data UUID 为 `1726EAC0-2168-4118-AFD6-19E12FE306E7`。全部源码版本、八核参数、平台状态开关及 4 GiB 窗口匹配；压缩 Data 与完整原始 APFS 数据校验一致，UUID 已嵌入本轮内核。

实际 Mach-O 中，358 项显示 vtable 的 slot 345 指向 `NativeLegacyDisplay::isTimingEnabled()`，旧 `opaque345()` guard 已消失；显示接管函数包含争锁重试的 `yield`。Clutch 的 `multiple_psets_enabled` 仍为 0，两个调度回调保持预期绑定。因此这轮显示修复与此前的单集合策略均已进入最终产物。

本轮完成源码修复、完整编译、下载及产物验证，未组装或临时启动第 63 版 `boot.img`，未刷写分区。当前第 62 版启动输入和旧镜像继续保留。显示超时是否完全消失、八核在线数量及持续触摸交互需要新的真机结果；逻辑 TimingEnable 查询不等于面板硬件时序验证，内存继续为 4 GiB。


## 第 63 版显示接管修复镜像临时启动（2026-10-27）

用户要求生成新内核并通过 fastboot 测试。使用已完成完整编译和二进制核验的第 63 版内核，以及同轮 trust cache、RAM Data，执行 `./unixnu payload`、`./unixnu bootimg`，生成 `out/oneplus13t/boot/stage7-run-63/boot.img`：87,957,504 字节，SHA-256 `af6090c46e4b56a5d83d201273a2bb67466bd13457c44921a3d9e56cd7b41149`。旧版镜像保留，当前本地启动输入更新为第 63 版。

回验通过 Android v4、空 ramdisk、与既有镜像相同的 3 MiB UEFI、160 MiB FAT；FAT 内实际内核、trust cache 和 RAM Data 与本轮构建逐一匹配，Data UUID 为 `1726EAC0-2168-4118-AFD6-19E12FE306E7`。实际 ADT 保留八个 CPU affinity、running/waiting 状态、19.2 MHz timebase、PSCI SMC 和 4 GiB 窗口；SMP、远端 GICR、自 IPI 与 CPU/RAM 状态开关匹配，触摸日志默认关闭。最终内核包含已验证的 slot 345 逻辑查询、争锁接管重试和 Clutch 单调度集合。

启动前只读确认序列号 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no`。再次核对镜像哈希后执行 `fastboot boot`，Sending 用时 2.016 秒、Booting 用时 0.337 秒，均返回 OKAY，总计 2.791s。日志保存在镜像目录的 `fastboot-boot.log`。未刷写任何分区。

这证明临时加载请求被接受。系统界面、`reg/online/T/I`、触摸及持续交互仍待用户反馈；fastboot 成功不能证明显示超时已消失或八核全部在线。若出现新 panic，应使用本轮第 63 版内核符号表定位。


## 第 63 版八核在线与触摸真机确认（2026-10-27）

用户在本轮 `fastboot boot` 后确认“进入系统且触摸正常”，并抄录屏幕状态：

```text
CPU reg=8 online=8 T=ff I=ff
RAM MiB=4096 free=24 avail=2368
```

用户注明 free 和 avail 两项随运行动态变化。对应设备为 OnePlus 13T / PKX110，序列号 `3B15BB01BAT00000`；测试镜像为 `out/oneplus13t/boot/stage7-run-63/boot.img`，SHA-256 `af6090c46e4b56a5d83d201273a2bb67466bd13457c44921a3d9e56cd7b41149`，使用前述同一 3 MiB UEFI 与第 63 版内核、信任缓存、RAM Data。构建源码为设备 `3c39bafed673ce1233f533e5b8193a1436d894a3`、主仓 `52560be15a7fde394dfd226f7fc3c98ba8de9bf6`、驱动 `14f50fce9778a8bb19ec6b0b7dc199863526c996`、SoC `37ccfbe5870fc079a4362d1972afba8cd6efb589`。

`reg` 读取 XNU 的 `processor_count`，`online` 读取 `processor_avail_count`；因此本次已确认八核注册并在线。`T` 和 `I` 分别把每核定时器与 SGI/IPI 非零计数转换为位图，`ff` 表示全部八个逻辑核均有记录。当前启用了 `armcpu-self-ipi=1`，所以 I 位图包含可能来自自测的中断；它不单独证明跨核请求在持续负载下可靠。当前 Clutch 单集合策略保留八核和两个硬件集群身份，尚未适配 Edge 的集群容量感知调度。

RAM 行来自 `gPhysSize` 与空闲／可用页计数，确认当前 XNU 窗口为 4096 MiB；free=24、avail=2368 是这一时刻的读数，不能当作固定预算或仅剩 24 MiB 可用的结论。设备物理内存为用户提供的 12 GB，但本轮没有扩大 UEFI 分配或 XNU 内存窗口。

此次观察确认了系统启动、八核在线、全部核的定时器/IPI 历史覆盖，以及 SMP 下的基本触摸。前一次显示 panic 没有阻止本轮进入系统；这还不能单独证明争锁就是原超时的唯一原因，也不能证明长期运行不再超时。跨核压力、持续交互、休眠恢复、CPU 频率控制、亮度、触摸边缘与多点等项目仍需专项验证。本轮只记录用户反馈，没有再次启动设备、刷写分区或修改运行代码。


## SM8750 GPU 资源候选临时启动（2026-10-28）

本轮在共享 SM8750 DTSI 中记录 GPU、GMU、GPUCC 和 GPU SMMU 资源，并在 13T 设备树记录芯片 ID `0x44050001` 与型号 `Adreno830v2`。这些节点保持禁用，设备配置仍未选择 GPU 或 Metal 组件。设备树转换器跳过禁用节点；回读确认新镜像中的内核、信任缓存和 RAM Data 与第 63 版逐字节一致，ADT 保留八核、4 GiB 窗口及根卷信息，未加入 GPU 节点。测试时相关 DTS 改动尚未提交；发布的设备源码 `830e21446dd45a1b8c0c7b350221ce60e87c2379` 和 SoC 源码 `b79d675e522383c29131ccda8529fda45e1f2852` 保留了测试镜像使用的 DTS 内容。

测试镜像为 `out/oneplus13t/boot/stage7-gpu-resources/boot.img`，87,957,504 字节，SHA-256 `34b8738bf6ad044df6045039971936644d32690fa354c524478aed51719e0a22`；Android v4 封装回读通过。对序列号 `3B15BB01BAT00000`、产品 `sun` 的设备执行 `fastboot boot`，Sending 和 Booting 均返回 OKAY，总计 2.656 秒，未刷写分区。用户随后反馈“进入系统，触控正常”。这确认了本轮资源记录下的系统启动和基本触控；没有 GPU 上电、命令提交、渲染或 Metal 加速的实机证据。

## Run 68 CPR Translation fault（2026-10-30）

用户通过 Windows fastboot 连接 13T，授权测试此前生成的最新 GPU 候选。核对序列号 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no` 后，临时启动 `out/oneplus13t/boot/metal-run-68/boot.img`。镜像为 100,491,264 字节，SHA-256 `9d607f44fcf661692d2d115057dcc0aaf8650a81fc4a315764cd78f77b4f4893`，与原打包记录一致。Sending 2.304 秒、Booting 0.337 秒均返回 OKAY，总计 3.041 秒；未刷写分区，日志为该目录的 `fastboot-boot-20261030.log`。

用户随后提供异常照片，并确认 `FAR=0x03D9A00C`、`X8=0x03D9A000`。照片显示 UEFI `CPRDxe.dll` 异常，`ELR=0xD2766FD0`，模块基址 `0xD2761000`，偏移 `0x5FD0`；`ESR=0x96000047` 对应同级 Data Abort、写访问、三级页表 Translation fault。尚未进入 XNU，也没有执行 A830/Metal 运行路径。

对实际 `Binaries/pagani/QcomPkg/Drivers/CPRDxe/CPRDxe.efi` 反汇编，`0x5FD0` 为 `str w9, [x8, #0xc]`，与故障地址一致。该版 UEFI 的 `GPUCC` 映射为 `[0x03D90000, 0x03D9A000)`，没有覆盖这次 CPR 写入所在的相邻页。板级内存表新增 `GPU_CPR`，地址 `0x03D9A000`、大小 `0x1000`，使用 Device MMIO 属性。`scripts/check-memory-map.py` 新增对应的访问覆盖检查：旧表会失败，修复后与既有 RAM、hardware-fence、CPU_Vectors 检查一起通过。

本地完整 UEFI 重建成功，FD 为 3 MiB，SHA-256 `cfa98cb97fe84a489ca79dc64369a9d9ea86b05d3030aaeecdfc5a30c7fbd9f2`；从实际 FD 中读回确认存在新的 CPR 描述符。修正版为 `out/oneplus13t/boot/metal-run-68-cpr-map-20261030/boot.img`，100,491,264 字节，SHA-256 `b021bd01b68e7a3a102597cb58f50b5b8002f1af27cf39a21102969f17891ad2`。Android v4 封装回验通过；解包比较确认 BootShim、stock DTB 和整个 192 MiB FAT 载荷逐字节不变，仅替换嵌入的 UEFI。因此内核、Metal Data、trust cache 和 ADT 继续使用同一 Run 68 输入。

用户随后确认重新连接 Windows fastboot。再次核对序列号、`product: sun`、`is-userspace: no` 以及修正版镜像哈希后，执行 `fastboot boot`：Sending 2.304 秒、Booting 0.338 秒均返回 OKAY，总计 2.984 秒，未刷写分区。日志为修正版目录的 `fastboot-boot-20261030.log`。用户随后反馈仍然异常；第二张照片中的故障偏移前进到 `CPRDxe+0x6054`。该指令为 `ldr w10, [x9, #0x32d0]`，后续循环在 `+0x32D4` 到 `+0x3310` 间写入。首版 4 KiB 映射只覆盖 `[0x03D9A000, 0x03D9B000)`，不足以容纳这组寄存器。原始失败镜像和第 63 版基线继续保留。

第二版将 `GPU_CPR` 扩为 `[0x03D9A000, 0x03D9E000)`（16 KiB），保留 Device MMIO 属性。回归检查覆盖最初的 `0x03D9A00C`、后续 `0x03D9D2D0` 和循环末端 `0x03D9D310` 的完整 32 位访问；原 4 KiB 表在第二处失败，新表通过，同时保留 RAM、hardware-fence 和 CPU_Vectors 检查。UEFI 经主仓 resolver 重建成功，最终 FD 和打包镜像均读回确认该映射。

第二版镜像为 `out/oneplus13t/boot/metal-run-68-cpr-map-v2-20261030/boot.img`，100,491,264 字节，SHA-256 `115a4116f436c7fc73d1d624b03df6d6ab5844d81539a891d9072371a4fb23d7`；FD SHA-256 为 `e99304f18b3abff82a2b6b863843b1d194146812e3b9daea1715bd52817f28ca`。解包确认 BootShim、stock DTB 和整个 Run 68 FAT 载荷与原镜像逐字节一致。

用户确认再次连接 Windows fastboot 后，核对设备为 `3B15BB01BAT00000`、`product: sun`、`is-userspace: no` 并临时启动第二版：Sending 2.295 秒、Booting 0.336 秒均返回 OKAY，总计 3.001 秒，未刷写分区。日志为第二版目录的 `fastboot-boot-20261030.log`。用户反馈“仍出现异常”并提供第三张照片：本次为 `ClockDxe+0x100A8`，模块基址 `0xD3020000`、ELR `0xD30300A8`、FAR/X8 `0x5080`、ESR `0x96000007`。尚未进入 XNU。

### 完整 GFX 映射与 UEFI 实测

`ClockDxe+0x100A8` 为 `ldr w10, [x8]`。X0 指向 `gpu_cc_cx_gdsc` 描述符，原寄存器偏移为 `0x5080`。实际 DALSYSDxe 的 GFX 表项在 `+0x4F900`，定义物理/虚拟基址 `0x03D00000`、长度 `0x100000`；GPUCC 寄存器组子项偏移 `0x94000`，CPR 子项偏移 `0x9A000`、长度 `0x4000`。因此这次 ClockDxe 预期访问应为 `0x03D99080`，屏幕上的 `0x5080` 表明基址没有建立。

`HWIODxe+0x17AC` 申请整个 GFX 段。`DALSYSDxe+0x43A4` 先查询段首的 GCD 类型，若尚未注册则调用 `AddMemorySpace`；现有 GPUCC、CPR、GPU SMMU 小段 HOB 与整个请求重叠，按 GCD 规则返回冲突。ClockDxe 随后使用未建立的基址，留下纯偏移地址。已确认这里分析的 DALSYSDxe、HWIODxe 和 ClockDxe 二进制与原 Run 68 固件逐字节一致；ClockDxe 保留原有 CESTA 显示保护补丁。

板级内存表以一个 `GFX 0x03D00000/0x100000` Device MMIO 区域替代上述小段。回归检查要求完整区域且不存在重叠的小段；上一版会失败，新表和既有 RAM 检查通过。UEFI 重建及最终镜像回读均确认完整映射。

镜像为 `out/oneplus13t/boot/metal-run-68-gfx-map-20261030/boot.img`，100,491,264 字节，SHA-256 `8a1a6fb5a17da313475a02a90df81247042f15f1e7c6fab28b50c0dcd3f76154`；FD SHA-256 为 `ec397f5f4646a43fa2e9a6bf6372efd3010facf181e311f3a13df600a9cfac07`。BootShim、stock DTB 和整个 192 MiB Run 68 FAT 载荷保持逐字节一致。临时启动 Sending 2.298 秒、Booting 0.337 秒均返回 OKAY，总计 2.964 秒；未刷写分区。用户确认“uefi部分没问题了，但是启动内核后panic”，随后提供 XNU panic 照片。这个结果确认本轮 UEFI 已完成并进入内核。

### XNU SMEM 读取异常

内核照片显示最后阶段为 `stage7: GPU board inputs`，随后发生 Kernel data abort：PC `0xfffffff00bfd9e58`、LR `0xfffffff00bfd9e40`、ESR `0x96000010`、FAR `0xfffffff9b9737000`，X8 为 `0x9E000`。ESR 对应同步外部访问中止。Run 68 的实际 `kernel.macho` 将 PC 定位到 `pagani_gpu_start+0x288`，指令为 `ldrb w10, [x10, x8]`，属于 `snapshot(g.smem, g.soc_snapshot)` 的源字节读取。

`PaganiGpu.cpp` 将 `0x81D00000/0x200000` SMEM 区域完整复制两次，其中首次读取到物理 `0x81D9E000` 时异常。读取 SoC 信息只需 SMEM 目录、全局分区条目头及 item 137 的字段；其他分区没有必要访问。修复移除两次整块复制和对应 2 MiB 临时分配，让现有有界解析器通过 volatile 访问读取所需元数据和字段；保留两次 SoC ID/SKU 一致性检查及 speed-bin 检查。

新增 host 回归将全局分区及目录以外的内存设为 `PROT_NONE`，分别验证 cached/uncached item 路径。该测试与 `scripts/check-gmu.py` 的固件、GMU/HFI、投票、SCM 和时钟/电源检查均通过 ASan/UBSan。当时启动镜像仍是原 Run 68 内核；后续重建和复测记录见下文。没有 GPU 上电、命令提交或 Metal 渲染成功的证据。

### Run 69：选择性 SMEM 读取修复重建

[Run 69](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41079321476) 从构建分支提交 `823a2fa2ea91a31f97d3a9c6be0c792ea745c543` 完成。加密包固定七个源码仓库及私有固件，主仓基线为已推送到个人 fork 的 `b6d0e445854d3f4cafb09e4ccf58c9c4aecc170d`。A830/GMU 与显示输入检查、XNU 编译和预链接、Turnip/Metal 插件及守护进程构建、签名和 Data 组装全部通过。加密输入归属已补入 packaging 区域；构建分支的移植记录检查及主仓 Docs 检查均通过。

下载后的实际内核在 `pagani_gpu_start` 中包含两次对 `Sm8750SocInfoGpuCode` 的直接调用，地址分别为 `0xfffffff00bfda0ec`、`0xfffffff00bfda190`。GPU 入口和共享解析器均为可执行的非 weak 符号。内核、配置和 Metal Data 对应 UUID `C6D2F70B-11E9-4A89-908C-C2C9B5711DF1`；owner trust 包含三个构建 CDHash，两个原始 trust 模块逐字节保持一致。

新镜像为 `out/oneplus13t/boot/metal-run-69/boot.img`，100,491,264 字节，SHA-256 `df36c514399f6a9e0a71f94443013318e60f188dd5873dfd916bf51b09353ba0`。它使用 Run 69 配套的 192 MiB FAT 载荷和已实测越过 UEFI 的完整 GFX FD（SHA-256 `ec397f5f4646a43fa2e9a6bf6372efd3010facf181e311f3a13df600a9cfac07`）。Android v4、空 ramdisk、实际嵌入 FD/FAT、kernel/trust/Data 文件及启动参数回读全部通过。此前各版镜像保留。

用户确认连接 Windows fastboot 后，重新核对序列号 `3B15BB01BAT00000`、`product: sun` 和 `is-userspace: no`，执行临时启动：Sending 2.292 秒、Booting 0.337 秒均返回 OKAY，总计 3.044 秒，未刷写分区。日志为新镜像目录的 `fastboot-boot-20261030.log`。用户随后确认“正常进入系统，但是刷新率差不多还是一秒一次”。这次启动已越过原 SMEM panic；约 1 FPS 是用户对画面更新的观察，不是计数器测量，也不能据此确认 GPU 加速。

核对 Run 69 实际内核：`native_legacy_gpu_offer` 在 `0xfffffff00bfe11f0` 仅执行 `mov w0, #0; ret`，因此最终 framebuffer 输出仍走 CPU 拷贝。实际启动参数含 `pagani-gpu=1`、`sheng-gpu-addon=1` 和 `offline-legacy-cpu-present=1`；`sheng-gpu-metal-opens=0` 表示不限连接次数。`pagani_gpu_start()` 失败只记录状态并返回，Stage7Probe 仍继续启动，因此正常进入系统不证明 GPU 初始化成功。60 Hz 软件 vsync 配置也不等于实测 60 FPS。当前没有 GPU 注册结果、Metal 客户端调用和命令完成计数等实机数据，GPU 状态继续保持未验证。


### GPU 低帧率排查与屏幕诊断（2026-10-31）

Run 69 已进入系统，用户观察约每秒刷新一次。官方 [GPU 适配流程](https://unixnu.com/porting/gpu)要求依次确认 GMU/HFI、CP/fence、user client、Metal 发布和呈现；同一现象可能发生在不同阶段。

| 参考实现 | 已记录的问题与处理 | 对 13T 的适用范围 |
| --- | --- | --- |
| [sheng / A740](https://unixnu.com/drivers/adreno740#shader-compilation) | 冷启动记录过 77 条 pipeline 约 43 秒、零 cache hit；采用 release 构建、shader 专化及缓存复用 | 若 GPU 提交/完成正常，但首次打开界面明显更慢，再检查 pipeline 编译与缓存。不能将这个耗时当作 13T 测量值 |
| [zeta / A660](https://github.com/none24smu/UniXNU-zeta#graphics-runtime-and-contiguous-allocation-stalls) | 实测客户端对象上限、连续物理内存搜索、GPU VA 耗尽和共享提交槽压力；相应修复具有各自的实测或待验证边界，黑背景和卡顿仍未全部解决 | 参考同一 Metal/Turnip/NativeAdreno 链路的分层诊断。GPU 代际不同，不照搬寄存器、频率或窗口值 |
| [Galaxy S25 A830 / Phosh](https://github.com/Azkali/phosh-termux-gpu#per-device-config) | 作者记录 Turnip 解锁后偶发竞争，`flushall,syncdraw` 串行化可缓解；A750 对照无需该设置 | 相同 GPU 代际，但运行于 Android KGSL，不证明 XNU 后端正常。串行化可能降低吞吐，本轮不启用此开关 |

较近的 [Ace 5 / A750 XNU 端口](https://github.com/tycykp/UniXNU-OnePlus-Ace5#hardware-support)仍明确标注只有准备与观察服务，没有 GPU 执行或 Metal 加速，因此不列为已修复对照。

Run 70 至 Run 78 的诊断候选复用 `pagani-platform-status=1` 的 CPU/RAM 状态栏，追加以下五行；Run 79 字段及轮询语义更正在文末记录。GPU 计数通过共享驱动的非阻塞 snapshot 读取；锁忙会显示 `Metal snapshot busy`，不会等待 GPU 操作完成。最后阶段和启动返回码独立保存，普通显示日志不会覆盖。

| 屏幕行 | 含义 |
| --- | --- |
| `GPU ... rc=...` | 最后 GPU 阶段与启动返回码，十六进制；`GPU Metal registered rc=00000000` 才说明注册流程成功 |
| `M open=... close=... who=...` | 插件连接授予/关闭累计数，以及最近尝试打开 accelerator 的进程名；不是当前连接数 |
| `CMD s=... c=... to=... bad=...` | 累计 user-client 提交、已观察 fence 完成并回收的作业、超时和 poisoned 作业数；启动自检命令不计入 |
| `API n=... err=... busy=...` | 已进入驱动核心的方法数、最近 IOReturn，以及连接因限额/槽位被拒绝次数；`busy` 不是 GPU 利用率 |
| `DISP ... fps ... ms ... KiB` | 约一秒窗口的成功 CPU 拷贝率、最近一次拷贝耗时和字节量；不代表面板刷新率或纯 GPU 渲染 FPS |

没有发布 GPU 或 snapshot 锁忙时，后两行改为已保存的 `P` 电源步骤/窗口/寄存器值与 `GMU` 阶段/固件/HFI 结果，不额外访问 MMIO。状态行会覆盖少量系统画面并增加诊断绘制开销。

先等待启动完成，再连续滑动界面并比较数秒间隔的读数：初始化失败先按阶段处理；连接数为零先查插件发现/发布；提交增长而完成停滞或超时增长先查执行/fence；完成持续增长但 CPU 拷贝耗时很大，则检查显示拷贝路径。计数只能定位阶段，正确像素和持续稳定性仍需实机确认。

本地 ASan/UBSan 已通过实际控制台边界、两秒帧率/空闲归零、panic 保留，以及实际 GPU snapshot 的未发布、锁忙、正常返回和进程名边界检查。诊断版完整构建已由 Run 74 通过；实机状态栏读数仍待观察。


Run 70 的 A830 snapshot 测试通过，但板级编译报 `PAGANI_STATUS_BYTES` 未声明。根因是候选配置仅覆盖 Stage7Probe/PaganiInput，BootProgress 仍解析到设备子模块的旧提交，因此云端控制台检查也执行了旧源码。候选配置现显式选择同一工作目录的 BootProgress；新增真实 resolver 路径断言在旧配置下失败，修正后通过。后续 Metal 编译改为只在内核构建成功后运行，失败日志仍由 always-upload 保留。Run 70 已停止，不作为可启动产物。


Run 71 已通过 A830 板级编译，随后早期控制台对象检查拒绝 `_bzero`。新增 `char gpu_lines[4][80] = {{0}}` 让 Clang 生成清零运行库调用；检查器打印整个未定义符号列表，首项 UBSan 符号并非本次拒绝条件。现只初始化各行首字节为 NUL。实际源码对象在旧写法下依赖 `memset`，修改后只剩 `snprintf`/`vsnprintf`；该对象依赖回归已接入 `test-stage7.py`，控制台 ASan/UBSan 与显示测试均通过。生产对象的运行库及 FP/SIMD 检查保持原样。Run 71 没有生成可启动镜像。

Run 72 在新增主机对象检查阶段遇到 macOS SDK 的 fortified stdio 宏与内核函数声明冲突。测试夹具现于 `stdio.h` 后取消 `snprintf`/`vsnprintf` 宏；本地注入同类宏可重现旧失败，修正后对象检查及 ASan/UBSan 均通过。生产内核检查未变，Run 72 未生成可启动镜像。

Run 73 的主机检查全部通过，但生产对象再次触发 `_bzero` 检查。XNU `MakeInc.def` 默认启用 `-ftrivial-auto-var-init=zero`，会清零整个栈缓冲区；此前主机对象测试遗漏了该选项。现对 GPU 文本缓冲区使用局部 `uninitialized` 属性，并通过 volatile 字节写入显式清零全部 320 字节，保留完整初始化。对象回归已加入 XNU 的自动初始化选项：旧实现出现 `memset`，修正后通过；控制台 ASan/UBSan 同样通过。生产检查保持启用。此次 GitHub 状态 API 滞后并间歇返回 502，直接下载 job 日志确认实际失败，未生成可启动镜像。

Run 74 完整构建与临时启动（2026-10-31）：

- [GitHub Actions Run 74](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41102040521) 成功，CI 提交 `5d3412df08c78cd513ab0ad3c3f7edbf5842bbed`，纯源码包 SHA-256 `ec6720449e12d69fb89d39b502713d6bab39483ad5c69c28a3b886fa038f17e1`。实际控制台对象检查、完整 XNU/A830 编译/预链接及 Metal 用户态构建均通过。
- 镜像为 `out/oneplus13t/boot/metal-run-74/boot.img`，100491264 字节，SHA-256 `fc5e815a54c9a1bbd51610e463481cfe52bd782867ca39215909c43942301e91`。Data UUID 为 `80761223-5759-4BDF-962E-4A19846CB850`。已核对新增 GPU 诊断函数为真实可执行的强符号，以及同轮 Data/信任缓存、实测 GFX UEFI、Android v4 和 FAT 回读。
- Windows `fastboot boot` 的 Sending/Booting 均为 OKAY，总计 3.227 秒；没有写入分区。日志在镜像目录的 `fastboot-boot-20261031.log`。用户确认已进入系统并看到新增 GPU 信息。具体状态值、滑动时的提交/完成计数，以及低帧率原因仍待记录。

### Run 74 GPU 电源阶段失败与关键时钟写入（2026-10-31）

用户从状态栏抄录：

```text
GPU power rc=ffffffff
Metal not published
P step=6 w=1 off=9008 val=8000000
GMU p=0 fw=0 hfi=0 proto=0
DISP（滑动时约 2 fps）386.3ms 12540KiB
```

`w=1` 是 GPUCC，基址 `0x03d90000`；`off=0x9008` 对应 `GPU_CC_CXO_AON_CLK`，物理地址 `0x03d99008`。按用户文本保留 `val=0x08000000`。状态停在关键时钟写入阶段，GMU 初始化尚未执行，Metal 服务没有发布。`ffffffff` 是板级将电源函数错误统一转换为 `-1` 的结果。

对照本地无修改的 [OnePlus 时钟源代码 745702d](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/745702d5ed2c0435f2b1d3bb78bc4f48422d4191/drivers/clk/qcom/gpucc-sun.c#L573)，六路关键 CBCR 只执行 `regmap_update_bits`；本端口的通用 `update()` 却额外轮询使能位。候选修复让 branch 先作掩码写入，再按原有模式选择延时或状态轮询；关键/AHB/DDRSS 路径遵循厂商 delay/skip 策略，普通时钟仍检查使能位和停钟位。其他 PLL、RCG、GDSC 检查以及后续 GMU、CP 和 fence 验证保持启用。板级现保留 `Sm8750GpuPowerOn` 的具体返回码。

新增软件寄存器模型保持 `0x9008` 的读值为 `0x08000000`，写入使能位后仍不回读该位：旧实现失败，修正后通过，并确认只作一次读取与一次写入。普通时钟使能位不保持时仍超时；81 个读失败点、38 个写失败点、五种有界停顿及既有 GMU/HFI/SCM/SMEM 回归通过。该模型验证厂商序列与退出条件，尚未证明候选可以在手机上完成 GPU 初始化。

`DISP` 显示的是 CPU 拷贝：本次约 12.25 MiB 用时 386.3 ms，与滑动时约 2 fps 相符。即使下一轮 GPU 初始化成功，现有 CPU 呈现路径仍可能限制帧率；本轮先处理电源阶段的退出。

Run 75 修正版已构建并临时启动：

- [GitHub Actions Run 75](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41110329224) 成功，CI 提交 `05bd77332e0a87d9b82f72e947e581a090e482b5`，纯源码包 SHA-256 `4271ac6adf847a26bde124e5a637e197320feec2275bcc324407e45c98062256`。云端执行了新的非保持使能位回归和全部故障注入检查，并通过完整 XNU/A830 预链接与 Metal 构建。
- 镜像 `out/oneplus13t/boot/metal-run-75/boot.img` 为 100491264 字节，SHA-256 `7a1a280333ee044495eac7f8b7aaf7cd5173ddde5204e21b868cbcfc532314af`，Data UUID `A61912C9-E87A-4FB8-99D3-385A9BE34F75`。下载内核哈希与云端日志一致，GPU 符号、同轮 Data/信任缓存、已验证 GFX UEFI 和 Android/FAT 回读检查通过。
- Windows `fastboot boot` 的 Sending/Booting 均返回 OKAY，总计 3.042 秒，未刷写分区。镜像目录保留 `fastboot-boot-20261031.log`。后续用户读数确认越过 `0x9008`，在 `0x9010` 超时，见下节；CPU 拷贝路径保持原样。


### Run 75 DEMET 时钟状态判定（2026-10-31）

用户抄录 `GPU power rc=ffffff92`、`Metal not published`、`P step=6 w=1 off=9010 val=8000000`；GMU 全为零，`DISP 386.4ms 12540KiB`。`ffffff92` 为 `-110`，说明上一轮已越过关键 CXO 写入，仍在普通分支时钟阶段超时。

同一 OnePlus 源码的 [gpu_cc_demet_clk](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/745702d5ed2c0435f2b1d3bb78bc4f48422d4191/drivers/clk/qcom/gpucc-sun.c#L276) 使用 `BRANCH_HALT_VOTED` 和 `clk_branch2_ops`。[clk_branch2_check_halt](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/745702d5ed2c0435f2b1d3bb78bc4f48422d4191/drivers/clk/qcom/clk-branch.c#L49) 在开启时接受 `CLK_OFF`（bit 31）清零，或 NoC FSM（bits 30:28）等于 2，不要求使能位读回。端口此前的 `mask=0x80000001 / value=1` 多检查了 bit 0，因而拒绝 `0x08000000`。

共用 branch 轮询现采用上述 HALT/FSM 条件，保留 500 微秒上限、MMIO 错误传播及 PLL/RCG/GDSC 和后续 GMU/CP 检查。回归先以 `0x9010=0x08000000` 重现旧失败；修正后，该值及 `0xa0000000` 通过，停钟且 FSM 不为 ON 的 `0x80000000`、`0x90000000`、`0xb0000000` 仍超时。全部 81 个读失败点、38 个写失败点、五种有界停顿与 GMU/HFI/SCM/SMEM ASan/UBSan 检查通过。此结果验证状态判定逻辑，实机是否继续进入 GMU 尚待下一轮镜像。


Run 76 已完成构建并下载，按用户要求停在本地取回阶段：

- [GitHub Actions Run 76](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41116080103) 成功，用时 25 分 56 秒。CI 提交为 `dc3b0501d74a6286ba13aebf5c5ea34dfd16869c`，纯源码包 SHA-256 为 `d138b75470defe11d3839ded8a4eda2b79efd30d285d553b6b7640fb2c5d8215`。HALT/FSM 回归、既有硬件模型、完整 XNU/A830 编译/预链接和 Metal 用户态构建均通过。
- 完整产物已下载到 `out/oneplus13t/actions/metal-run-76/`。`kernel/kernel.macho` 为 128344064 字节，SHA-256 `54fab07ecaa0b23ba6baf61419e1a449247c00651e0fbc4e5708f1b4e9b2e26d`，与云端预链接日志一致。实际 Mach-O 为 arm64，电源、GPU 启动及诊断入口均为可执行强符号；内核和同轮 Data UUID `2459A7A6-B0FE-4CF3-992A-8CDF16E7A155` 匹配，配套 Metal Data 和信任缓存已取回。
- 本轮未组装 `boot.img`，未执行 fastboot 或刷写。用户要求休息后再继续实机测试；新判定能否越过 DEMET 并进入 GMU 尚未验证，CPU 拷贝路径没有改变。


Run 76 后续临时启动（2026-10-31）：用户再次连接 fastboot 并明确要求开始测试后，已组装同轮镜像 `out/oneplus13t/boot/metal-run-76/boot.img`，100491264 字节，SHA-256 `a249b0c90b9a3d8270f1de96ce1681bb39cb59a03d33d1c59c553cb3dff9683e`。GPU 可执行符号、Data UUID、原始/owner 信任缓存、已验证 GFX UEFI、Android v4 和 FAT 内容回读均通过。目标为 `sun`，`is-userspace=no`；Windows `fastboot boot` 的 Sending/Booting 均返回 OKAY，总计 2.984 秒，未刷写分区。镜像目录保留 `fastboot-boot-20261031-040041.log`。新的 GPU/P/GMU 或 M/CMD/API 状态仍待用户观察，尚不能确认越过 DEMET 或 GPU 执行成功。


### Run 76 越过电源阶段，SMMU 失败位置待细分（2026-10-31）

用户读数为 `GPU SMMU rc=ffffffff`、`Metal not published`、`P step=7 w=0 off=71010 val=8000003`，GMU 全零，显示拷贝约 `253ms 12530KiB`。按原文保留寄存器值 `0x08000003`。电源函数已返回成功；程序随后经过 secure CX 调用和总线投票，进入 SMMU 准备。GMU 启动尚未执行，GPU 加速仍未建立。显示耗时与上一轮不同，但本轮没有修改 CPU 拷贝实现，不能据此归因于 GPU。

`prepare_smmu()` 的 ID1 布局检查、上下文占用、ACTLR 回读、MMIO 绑定和 GMU/GPU 上下文配置此前都汇总为 `-1`。当前读数无法确定具体分支。手机保存的 live DTB 中 `/soc/kgsl-smmu@3da0000/qcom,actlr` 为 `0 3ff 32b`，与现有写入匹配；本轮不改变 ACTLR、上下文银行/流选择或已有拒绝条件。

下一版保留具体错误码，并在 `GPU SMMU ID/banks/ACTLR/bind/GMU/GPU` 中显示最后进入的阶段。失败时后两行改为：

- `SMMU i1=... i2=... off=... v=...`：保存的 ID1、上下文报告的 ID2、前置检查寄存器偏移及读值；读写回调失败前将读值设为 `ffffffff`。
- `CTX c=... s=... p=.../... r=.../... mm=...`：`c=0/1/2` 为前置检查/GMU/GPU 上下文，`s` 为上下文步骤，`p`、`r` 分别是编程和流路由的阶段/状态码，`mm` 为已有报告的回读差异位图。GPU 上下文报告目前不填差异位图，`c=2` 时的 `mm=0` 不证明回读一致。

这些行只读取既有快照；完成 SMMU 后恢复 P/GMU 行。实际板级函数的软件测试覆盖五个读失败点、两个写失败点、非法布局、两个活动上下文拒绝、ACTLR 不匹配、绑定及 GMU/GPU 错误码，以及诊断期间零 MMIO 访问。保持拒绝活动上下文和读写失败；是否需要修改硬件初始化序列，等待新阶段与寄存器读数。


### GPU 汇总候选：SMMU 资源选择、内存分配与 GPU 呈现（2026-10-31）

用户要求继续参考可用 GPU 实现，补齐缺项，完成云端构建并在本地生成 boot.img，待其醒来后再测试。Run 77 的诊断构建已取消，以下改动合入下一次完整构建；本轮不操作手机。

SMMU 分配依据包括 [OnePlus arm-smmu-qcom.c](https://github.com/OnePlusOSS/android_kernel_oneplus_sm8750/blob/745702d5ed2c0435f2b1d3bb78bc4f48422d4191/drivers/iommu/arm/arm-smmu/arm-smmu-qcom.c#L471-L489) 和 [hummer 的同芯片 GMU 探针](https://github.com/2426120557/UniXNU-hummer/blob/286fd7576935fb719359e2d7ed50b86df6ecac86/package/HummerAdrenoBringup.cpp)。厂商将 context bank 0/1 留给 GPU，其他客户端从 bank 2 分配；原 13T 接线使用 GMU bank 1，现改为从 2 开始选择未启用且无有效路由引用的 bank。GPU 仍使用 bank 0。hummer 记录固件在 slot 2 留有有效路由；它提供同芯片初始化经验，并未证明完整 A830 Metal 加速。

新增共享 `Sm8750GpuSmmuPrepare` 检查全局状态、完整流表、目标 SID 0/1/5 的精确或掩码冲突，以及 bank 占用。仅选择无效槽位，复查后写入并回读 FAULT，再交给现有 ArmSmmu4K 建立翻译。有效固件路由保持不动，已占用 GPU bank 0、SID 冲突或资源不足均停止初始化。保留 ACTLR `0x32b`、页表属性、地址范围与后续 GMU/CP/fence 检查。这个改动补齐了源码可确认的接线缺项，Run 76 的具体失败分支仍未得到实机读数验证。

[zeta 的连续内存停顿记录](https://github.com/none24smu/UniXNU-zeta/blob/eb489285a1d9153872f00c93ebb519a269b249b5/README.md#graphics-runtime-and-contiguous-allocation-stalls)指出，普通大 BO 在连接锁内优先搜索连续页，会扫描和整理大量内存。13T 复用已有 pool/离散页分配，移除这个额外搜索；显式要求连续内存的调用及 GPU 固件、ring、页表仍保持连续性要求。没有扩大 BO/GPU VA 上限。现有对象上限已为 16384，无需再套用 zeta 的旧 1024→4096 补丁。

显示连接参考 [sheng 的 LegacyDisplayProbe](https://github.com/UniXNU/UniXNU-sheng/blob/08cde20edc3254ed6f7df8d0f5384fb887786e8f/package/LegacyDisplayProbe.cpp) 和[官方 framebuffer 接口](https://unixnu.com/drivers/gop-framebuffer)。候选编译并延迟注册现有 NativeGOPPresenter，将其挂在 IOResources 下并引用真实 framebuffer provider；仅当 GPU 初始化、自检和 Metal 服务注册全部成功且 `sheng-fb-gpu=1` 时启动。插件通过现有 handoff 连接执行 GPU blit，完成后退休显示交换。GPU/客户端未就绪时保留 CPU 拷贝；映射失败、拷贝失败或 handoff 客户端关闭会释放所持帧并通知回退。新增任务归属检查避免另一个进程领取或完成当前帧。插件退出服务循环时关闭 handoff 连接。没有修改 DPU 时序或启用直接页面翻转。

状态栏中的 `CMD ... P=成功/失败` 记录 GPU 呈现完成次数；`DISP` 继续只统计 CPU 拷贝，GPU 呈现开始后其 fps 可能降为零。SMMU 行改为 `SMMU p=... b=... i1=... off=... v=...`：`p=1..6` 对应全局检查、流表扫描、bank 选择、复查、FAULT 写入和完成；`b` 是选择的 GMU bank，选择前为零。CTX 行继续显示上下文阶段和底层状态，GPU 上下文也补齐回读差异位图。

主机检查覆盖实际资源选择函数的普通/EXIDS 流有效位、掩码冲突、固件路由保留、bank 2 占用后的选择、资源耗尽和全部 I/O 失败点；实际 presenter 检查覆盖启动条件、尺寸、任务归属、完成、映射失败及关闭回退。离散页回归在旧分配策略上触发连续搜索断言，修改后通过分配、映射、提交、fence 回收与释放，显式连续请求失败时不降级。完整云端构建与镜像回读结果将在本节补充。所有这些检查均不执行设备 GPU shader，正确画面、实际帧率及长期稳定性等待真机测试。


本地完成状态：SMMU/GMU/HFI/电源、presenter、碎片 BO 完整生命周期、GPU 上下文回读差异、Metal 配置与显示/输入回归已通过。新源码包为 `out/oneplus13t/ci/metal-enhanced-sources-20261031.tar.gz`，156221 字节、7 个仓库/55 条目，SHA-256 `1cfbf66371c6f52cdeca1b2fe2cac22bc76b7546d38c506df13dfaf460df68e5`；已审计不含固件、DTB、密钥或二进制补丁。CI 工作树的本地提交为 `b8942ef`。准备了独立 `metal-device-run-78` 配置及镜像回读脚本，但尚未执行完整构建或生成本轮 boot.img。

平台自动审批两次拒绝将该源码包推送至已有 `IssacL04/UniXNU-Pagani_SM8750:codex/a830-metal-20261028` 分支。第二次已提交用户对此仓库/分支的明确源码包授权和后续构建持续授权，审批仍要求本次用户直接重新批准；新提交保持本地。当前 Linux 主机没有完整 XNU 交叉工具链，备用安装流程需要构建专用 clang、ld64 并安装系统工具，不能直接用现有环境产出同等内核。已向用户请求平台要求的批准，等待后再继续构建、下载和打包。未操作手机，未把此前 Run 76 的镜像当作本轮产物。


后续授权与构建（2026-10-31）：用户已直接授权本次源码包推送、构建并生成本地 boot.img。`b8942ef6e3c1f0e9cbbed7b54fe785fc0c6dd82e` 已成功推送至现有 CI 分支；[Run 78](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41166974317) 已启动，配套文档检查成功。前述审批阻塞已解除，继续完成新产物下载和镜像组装；手机测试仍等待用户另行安排。


### Run 78 汇总镜像已生成，等待实机测试（2026-10-31）

[Run 78](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41166974317) 全部成功，构建用时 28 分 32 秒。源码包对应 CI 提交 `b8942ef6e3c1f0e9cbbed7b54fe785fc0c6dd82e`；本地与 macOS 云端均通过 SMMU 资源选择、presenter 归属/关闭回退、离散 BO 生命周期、GPU 上下文回读差异，以及既有 GMU/HFI、电源、显示和输入回归。完整 XNU/A830 编译、最终链接/预链接和 Metal/Turnip 构建、签名、Data 安装均完成。日志中的首次 bootstrap 链接在组件 archive 尚未生成时报告预期的未定义符号，后续组件构建、最终链接和预链接成功；最终内核哈希已与下载文件逐字节核对。

| 产物 | 本地路径或身份 |
| --- | --- |
| 内核及同轮输入 | `out/oneplus13t/actions/metal-run-78/` |
| 内核 | `kernel/kernel.macho`，128393216 字节，SHA-256 `7521ed4180e85eef7a35394711aa6b7e12d9aff3492dc32cd06b8b63024b4007` |
| 可测试镜像 | `out/oneplus13t/boot/metal-run-78/boot.img`，100495360 字节 |
| 镜像 SHA-256 | `d6a3858561769553943822ae8d57deab0003d9419e2e82dc78bb931170455d4e` |
| Data UUID | `4C02592E-3207-4785-967B-D8D1C5314E1B` |
| 打包记录 | 同目录 `boot.json`；`out/metal-candidate-run-78/packaging.log` |

本地打包复用已经实机通过的完整 GFX UEFI（SHA-256 `ec397f5f4646a43fa2e9a6bf6372efd3010facf181e311f3a13df600a9cfac07`），嵌入 192 MiB FAT payload。新增 `Sm8750GpuSmmuPrepare`、presenter/offer/close 以及 GPU 诊断入口均为最终内核中的非弱可执行符号；SMMU/CTX 与 `CMD ... P=成功/失败` 字符串存在。内核和 Data 的 UUID、三个 owner CDHash 与原始信任模块、Android v4 容器、空 Android ramdisk、完整 FAT 及 kernel/trust/Data/启动参数回读通过，`sheng-fb-gpu=1` 确认写入镜像。原 CPU 基线配置保持不变。

任务停在本地镜像生成与验证，未执行 fastboot 或写入分区。下一轮先观察 GPU/SMMU/CTX 阶段；若 Metal 已发布，再观察滑动时 CMD s/c 和 P 成功/失败计数。DISP 只统计 CPU 拷贝，GPU 呈现接管后该计数可能为零。Run 76 的具体 SMMU 失败原因、新资源选择是否通过、GPU 画面正确性和帧率均仍待实机验证。


Run 78 后续临时启动（2026-10-31 18:46，UTC+8）：用户连接 fastboot 并明确要求测试后，重新核对镜像大小及 SHA-256；设备为 `sun`，`is-userspace=no`。Windows `fastboot boot` 的 Sending 返回 OKAY（2.297 秒）、Booting 返回 OKAY（0.339 秒），总计 3.010 秒，未刷写分区。日志为 `out/oneplus13t/boot/metal-run-78/fastboot-boot-20261031-184620.log`。已请求 GPU/SMMU/CTX 或 M/CMD/API/P/DISP 读数；手机是否进入系统、SMMU/GMU 是否推进和 GPU 是否呈现尚待用户观察。


### Run 78 GPU 呈现确认与下一版诊断（2026-10-31）

用户确认进入系统，目测滑动约十几帧。静止时读到 `GPU Metal registered rc=00000000`、`M open=4 close=2 who=WidgetRendere_D`、`CMD s=1039 c-1039 to=223671 bad=0 P=518/0`，API 调用数约 11548 且变化，随后出现 `err=e00002c7`。原文的 `c-1039` 按完成数 1039 解读。初始化、自检和服务注册已通过，提交与完成数相等，GPU 呈现完成 518 次、失败 0 次。该观察支持 GPU 命令和呈现已运行；准确帧率、着色器像素正确性及长期负载仍未测量。

`to` 来自 fence wait 的未完成结果，包含零超时轮询，223671 不能解释成同样次数的 GPU 卡死。`Metal snapshot busy` 由诊断 try-lock 失败触发，原显示因此切到 P/GMU 行。`e00002c7` 是 `kIOReturnUnsupported`；已有 GetStatus 路径缺少 status provider，但仅凭返回值还不能确定调用方法。下一版记录方法编号与返回值的同一次调用快照，不改变接口返回值或时钟策略。

新增和调整的字段：

| 字段 | 含义 |
| --- | --- |
| `M~` | 当前 GPU 锁忙，显示上次成功采样；不切换成初始化失败行 |
| `CMD ... poll=...` | fence 未完成的轮询次数，取代易误解的 `to` |
| `API ... m=... err=...` | 最近核心方法编号及其返回值；`m=8` 是 GetStatus，`m=6` 是 WaitFence |
| `CLK req=...MHz` | 已向 GMU 成功请求的档位频率；不是硬件频率测量，当前没有运行期调频 |
| `busy=0/1/?` | GMUAO GPU 忙闲位的一次采样；读取失败为 `?`，不是利用率百分比 |
| `SPactive=?/6` | 配置包含 6 个 SP；活动 SP 数无法可靠读取，保留 `?`，不显示为 0 或 6 |
| `DISP G=...fps/...ms` | GPU 呈现完成率，及最近成功帧从 offer 到完成的耗时，含交接、映射和等待 |
| `C=.../...` | CPU 回退拷贝的 fps / 最近一次耗时 ms；GPU 接管后可以是 0 fps，旧耗时仍保留 |
| `O=...ms` | 上次状态栏调用的耗时；包含采样、栅格化或缓存覆盖的本次工作 |

忙闲位依据 OnePlus SM8750 graphics-kernel `6a196f79f77acd55cf302e1696c038e4cad99254` 的 `adreno_gen8.c:gen8_hw_isidle` 与 `gen8_reg.h`，对应 GMUAO `0x23b0c` 的 bit 23。只有启动成功、GPU OOB 持有且 GMU 未 poisoned 时才单次读取；初始化失败路径仍不做诊断 MMIO。公开源码没有为 `SP_STATUS` 提供可确认的活动核心掩码，暂不读它，也不把 shader 总数或 CPU 核数冒充活动数。

状态每秒最多采样和栅格化 4 次。新画面会覆盖日志区域，因此每帧仍以连续写入覆盖缓存像素；显示不会因为限速而隔帧消失。缓存覆盖 80 个文本列，保留屏幕宽度、行尾和高度边界；panic 后停止采样和绘制。FPS 按至少 1 秒的计数差计算，静止后回到零；各显示值在 9999.9 饱和。这个改动减少逐字逐列绘制，但实际加速幅度要由新镜像的 G/C/O 读数判断。

主机回归已通过：实际诊断函数的未发布/首次锁忙/缓存锁忙/方法返回配对，GPU presenter 耗时，GMU 忙闲采样前置条件与失败，缓存字形一致性、250ms 采样边界、新帧覆盖后的恢复、帧率归零、边界和 panic 保留，以及现有 A740/A830、GMU/HFI/电源和显示运行时符号检查。新内核和镜像尚待云端构建。

Run 79 已触发：源码提交 `8bd34b4b1f352a83fe21fcf72bf686e229b28f6b`，纯源码包 168710 字节，SHA-256 `9ff57ae0e49d7277864cd6bea4e87751d6c2a3c49fe7b50c032cdc09f441f674`。已推送至原 CI 分支，文档检查通过；[完整构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41196229588) 进行中，独立本地打包树已准备。


### Run 79 日志与计时镜像完成（2026-10-31）

[Run 79](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41196229588) 构建成功，21 分 41 秒。实际云端检查包含新的诊断缓存、GMUAO 采样门限、presenter 耗时、控制台缓存与帧率回归，随后通过 XNU/A830 生产编译、最终链接/预链接、Metal/Turnip、签名和 Data 安装。

- 本地内核与配套输入：`out/oneplus13t/actions/metal-run-79/`。`kernel/kernel.macho` 为 128397312 字节，SHA-256 `42ba2198944c7a4aa4cea8598ea5f160568cec91b56730d2fb46c7d7ceb31930`，与最终预链接日志一致。
- 本地镜像：`out/oneplus13t/boot/metal-run-79/boot.img`，100499456 字节，SHA-256 `ebe45129843cf7234b1c37107bf365e7aa8ab8f6d2fd7952a5148eb8bbab5ea3`。打包记录为同目录 `boot.json` 和 `out/metal-candidate-run-79/packaging.log`。
- 同轮 Data UUID：`884DF059-65A8-4463-A044-8C3D57EA13F4`。内核、Data、三个 owner CDHash 与原始信任模块配对通过。已验证 GFX UEFI、Android v4 容器、完整 192 MiB FAT、内核/信任缓存/Data/启动参数回读通过。
- 实际内核包含新的 `CMD ... poll`、`M~` 格式、API 方法号、CLK 请求频率/忙闲/未知 SP 活动数和 G/C/O 计时格式；诊断与呈现入口、`native_gop_gpu_last_ns` 均为已定义强符号。

用户选择“先生成本地镜像，暂不启动”。本轮停在本地镜像验证，没有执行 fastboot 或操作手机。Run 78 文件保留。Run 79 的实际请求频率、忙闲读数、活动 SP 数（当前不可得）以及帧率改善尚无实机结果。


Run 79 后续临时启动（2026-10-31 20:37，UTC+8）：用户重新连接 fastboot 并明确要求测试，已核对上述镜像 SHA-256、设备序列号和 `sun` / `is-userspace=no` 身份。Windows `fastboot boot` 的 Sending 返回 OKAY（2.297 秒），Booting 返回 OKAY（0.338 秒），总计 3.001 秒，未刷写分区。日志为 `out/oneplus13t/boot/metal-run-79/fastboot-boot-20261031-203720.log`。已请求静止及连续滑动约 10 秒时的 CLK、DISP、API 三行，以及系统启动和流畅度观察；这些运行结果尚未收到。


### Run 79 实机反馈与 Run 80 呈现开销修复（2026-10-31）

用户确认 Run 79 可以进入系统，但滑动没有更流畅，最高约 15 FPS。静止读数为 `API n=9933 m=4 err=00000000 busy=0`、`CLK req=222MHz busy=0 SPactive=?/6`、`DISP G=0.0fps/72.2ms C=0.0/339.1 O=27.1ms`；滑动时 busy 变为 1，API 偶见 `e00002d6`（超时）和 `e00002c7`（接口不支持）。静止时的 72.2/339.1 ms 是最后一次 GPU 交接/CPU 拷贝耗时，保留到下一次完成；没有新帧时 FPS 为零。27.1 ms 显示状态栏每帧覆盖仍有明显开销。

Run 80 源码修复两条重复路径。NativeGOPPresenter 为当前任务保留最多 6 个 surface 映射，并返回稳定映射编号，让 Metal 现有的 4 项导入缓存能够命中；容量外保留逐帧映射，连接关闭或映射失败时释放全部映射并回退。GPU 客户端通过新增可选方法协商日志行范围，GPU blit 和 CPU 拷贝/黑屏填充都避开该范围；协商成功后 BootProgress 每 250 ms 更新一次，不再每帧写回日志。旧客户端保留逐帧覆盖行为。像素校验也跳过日志区域。

`M` 行新增 `map=创建次数/命中次数`，`API` 行新增 `E=最近非零错误方法/返回值`；当前方法和返回值仍保留。`DISP` 行末显示 `4Hz` 或 `frame`，O 仍是最近一次实际绘制耗时，不能乘以屏幕 FPS 估算 4Hz 模式开销。GPU 请求频率未改变，活动 SP 数仍未知。新增映射生命周期、容量上限、失败回退、日志行避让/边界、4Hz 无写入和错误保留回归；ASan/UBSan、GMU/SMMU/presenter、A830 软件 runtime 与 Stage7 检查通过。生产构建、同版本镜像打包和实际帧率改善待验证。


### 60 FPS 目标的缓冲区对照（2026-10-31）

用户要求继续参考其他仓库和主仓，目标为稳定至少 60 Hz 的画面刷新。实际完成 60 帧/秒要求持续帧间隔约 16.67 ms；`sheng-vsync=60` 只设置软件通知节奏，面板硬件 vblank/TE 还没有驱动，不能据此认定实际稳定刷新率。

- 当前 Adreno740 `5c8c1453c67d6ef6b10ec43ab1f8fc570a2f33e1` 和 AdrenoMetal `ce5e19e33e05e1873d38d818e23cabfe0ac708c3` 已是 2026-10-31 查询到的各自主仓 main。前者已取消每次提交的全局 TLB 清空并缩减 IB/缓存审计；现有 per-client 表为 16384，不能套用 zeta 较早的 1024→4096 容量补丁。
- [主仓 AdrenoMetal 文档](https://unixnu.com/drivers/adreno-metal)记录 sheng 在 120 Hz 请求下运行桌面和空闲 shader priming；[sheng 配置](https://github.com/UniXNU/UniXNU-sheng)明确这仍是 timing request，未提供可迁移到 A830 的持续帧耗时分布。
- [zeta 的运行记录](https://github.com/none24smu/UniXNU-zeta#graphics-runtime-and-contiguous-allocation-stalls)记录映射缓存 1008 次命中/3 次 miss、堆 alias 转换以及普通 BO 连续分配的长扫描。当前 A830 已采用普通 BO 的 pool/scattered 路径；本轮使 presenter 的稳定映射编号接通现有 Metal 导入缓存。为了保持借用地址的生命周期，6 个映射以内复用，超出仍逐帧导入；不直接淘汰用户态可能引用的映射。
- [zeta 堆复用补丁](https://github.com/none24smu/UniXNU-zeta/blob/main/package/NativeMetal-zz-heap-aliasing.patch)指出前端未转发 `makeAliasable`。当前版本也没有该转发且固定返回不可 alias。已核对锁定 metal2vulkan `720ef1ce9ae2a2068999a8675717418b9416283e` 的接口，补齐 buffer/texture/view 的 alias 操作及真实 heap/offset，使自动 heap 能复用仍保留对象的存储。复用检查覆盖重复调用、旧对象释放不误释放新对象、placement heap 和非 heap 控制；需要 macOS 执行真实前端/Rust bridge，已加入云端流程。
- [zeta 同源 Turnip 提交修复](https://github.com/none24smu/UniXNU/blob/ios26-ufs-owner-root/patches/mesa/turnip-submit-backpressure.patch)针对 8 个共享 job 槽被其他客户端占满。原逻辑在本进程旧 fence 已完成时可快速耗尽 64 次尝试并误报 DeviceLost；现改成同一个 5 秒截止时间，并在 busy 后让出 100 微秒。ASan/UBSan 实际函数测试通过 200 次临时 busy、无本地 fence、永久 busy、真实超时/错误、无竞争路径，旧 64 次逻辑在同一测试中失败。该等待只发生在 busy 时，不为正常提交增加延迟。

zeta 后续报告仍有 55–83 ms 的呈现窗口和画面问题，因此上述机制是可参考的修复依据，不能作为已达到 60 FPS 的证据。本轮不删除同步/缓存维护或放宽错误判断；保留每帧实际完成才计数。新镜像需要在连续滑动和多次切换应用时检查 G 帧率、G/O 耗时、map 命中及错误计数，达到持续 60 FPS 后再评估更高刷新率。


Run 80 构建准备：纯源码包 `out/oneplus13t/ci/metal-buffer-reuse-sources-20261031.tar.gz` 为 189561 字节、7 个仓库/59 个文件项，SHA-256 `3086e9833beabe0d26592e0869b8005e6fda3f99c84b4eabd7b3134185a92b5c`。本地 CI 提交 `dd148ec` 固定该输入以及 host heap 回归步骤。自动权限审核拒绝向既定 `IssacL04/UniXNU-Pagani_SM8750` 的 `codex/a830-metal-20261028` 分支推送，理由是要求本轮直接确认具体目的地；已请求确认，尚未触发新构建。独立 Run 80 profile/config/tree 和同版本打包检查已准备，Run 79 镜像保留。新 kernel/boot.img 尚未生成。


用户随后明确授权本次源码包推送、构建并生成本地 boot.img。原推送已成功，提交为 `dd148ec4f13fad7ab9c0790455f9889e82b8afb8`；文档 CI `41204382448` 通过。[Run 80](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41204396477) 已启动，并包含真实 Metal/Rust 堆复用回归。独立 Run 80 解析树的 Stage7 与外设检查通过。尚未下载新内核或操作手机。


Run 80 attempt 1 在 A830/显示/输入/提交背压回归通过后，下载 Apple OS 输入时收到截断的 8 MiB HTTP 响应：`IncompleteRead(819200 bytes read, 7569408 more expected)`。未进入生产编译；失败日志保留在 `/tmp/pagani-run80-failed.log`。已重跑同一个 run，源码、配置和输入哈希不变。


对 60 FPS 目标补充一项：Run 80 的 4 Hz 模式仍在每次刷新时写回整块日志，并同步占用显示完成路径。后续候选在已协商保留日志区域后，只栅格化和写回变化字符；第一次绘制完整清屏，旧客户端仍完整覆盖，退出保留模式后恢复原行为。实际控制台 ASan/UBSan 测试确认：只改变 CPU 数字时，旧字符位置的哨兵保持原值，变化字符正确更新，奇数 stride 的 32 位写入、行尾、屏幕上下边界及 panic 冻结仍通过。此处减少总写入量，实际 O 耗时仍待新镜像测量。


### 上游 GPU 分支接入与 389 MHz 候选（2026-10-31）

用户取消 Run 81 后要求拉取新 GPU 修复，并在下一版尝试全核心调度和适当提高频率。Run 80/81 已取消；本轮保留 surface 映射缓存、heap alias、日志区域避让和变化字符更新，继续使用 iPadOS 17.7.11。UniXNU main 合入上游 `67df14de`，本地合并点为 `575e0492`；新的 GPU 实现来自上游 `feat/ipados27-gpu-parity`，没有切换到 iPadOS 27。

依赖固定为 Adreno740 `7fa13d4421e773f11a5196b5098d2362c07fe926`、AdrenoMetal `77cb2075b5500488ec2f8b181445d6496a08ec15`、ArmSmmu4K `1811b6d1a398ce0cab4e6143b610610f6ea59067`、GopFramebuffer `74ff4c4165c0d84bbca82b1ec732677d2d62a98b` 和 metal2vulkan `624bab3918de5b978e1101517abca2b4fa426565`。配套导入 GPU 构建脚本、Turnip BO 缓存/提交依赖/图块路径和 22 个 Metal runtime 补丁。后者已在锁定源码上逐一应用通过。

新版 user BO 从系统 pageable 内存分配并 wire，不再预留板级 512 MiB BO 池；分配/释放和 fence 轮询移出共享锁，页表与对象索引按需增长，每个用户连接有自己的 GPU 地址空间。A830 的 AQE 和较大 SQE 映射进入每个进程页表；板级提供实际 context 与 SMMU 输入位宽。Gen8 CP 页表包使用三个 payload dword，时间戳使用 OnePlus graphics-kernel `6a196f79` 的 `GEN8_CP_ALWAYS_ON_COUNTER_LO=0x8e7`。未开放 SCM CP aperture 时继续使用上游的 CPU 页表切换路径。缓存一致性开关沿用原资格要求。

板级启动策略从匹配 speed-bin/SKU 的原机 OPP 表选择不超过 389 MHz 的最高档，六个现有 profile 均选中 389 MHz，使用其 level 60 电压投票和 bandwidth index 4。请求通过原有 `Sm8750GmuSetPerformance` 完成，CLK 仍显示 ACK 后保存的请求值，不能视为实时测频。A830 沿用原厂三 slice、六 SP 全拓扑配置；Metal 的 `gpuCoreCount` 在 A830 构建中从上游固定 8 改为 6，供 MPS 选择内核规模。`SP_PERFCTR_SHADER_MASK=0x3f` 是计数器选择，不被当作核心上电或活动证明；`SPactive=?/6` 继续明确活动数未知。

提交 busy 保留同一个五秒截止时间和每次 100 微秒让出；真实失败仍上报。源码包同时保存公共 submodule gitlink，并在恢复补丁后更新对应依赖，避免云端静默使用旧 SMMU 接口。当前完成源码合并与主机验证，生产构建、实际频率和持续 60 FPS 仍待新镜像验证。


Run 82 已提交构建：UniXNU 合并点 `575e0492` 已推送至 `IssacL04/UniXNU_Enc3l/main`。CI 输入提交 `87b8ed37b2bb8a9d63ec1e69899b91d4495f06dd`，纯源码包为 229626 字节、7 个仓库/62 项，SHA-256 `4109d2d4ed53b0bb0d141991209326cfbbfbeaa70369077f0452fdd162d40e77`。[Run 82](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41207690832) 使用固定输入并复用 Run 69 固件。主机 A830/GMU/SMMU、system BO、每进程六类 GPU 缓冲区映射（含 SQE/AQE）、user-client 和提交背压回归通过；生产编译与本地 boot.img 尚在处理。

Run 82 在 macOS 主机检查阶段因测试夹具残留 `native_adreno_pool_mib` 未使用变量失败，尚未生产编译。旧池的生产配置已删除；现同步删除夹具变量，Clang 的 SMMU/presenter 和完整 A830 软件 runtime 检查通过，GCC 的 SMMU 检查通过。新版源码将继续构建。

Run 83 在 macOS 通过 GMU/HFI/389 MHz 投票、SMEM、SMMU/presenter 和 A830 初始化检查后，GMU context 测试链接缺少可选 `native_pmap_user_mappings`。Linux 的 weak 声明被错误用于 Apple host；已将 Linux 主机限定为 `weak`，Apple 主机和生产环境保留 `weak_import`，同样修正 `native_gpu_dcvs` 声明。

Run 84 重现 Apple host 的可选 pmap 符号链接失败，仅修正 weak 属性不足。已沿用上游 `test_system_memory.cpp` 的 pmap 替身，补齐 GMU/GPU context 与 user-client 夹具；后者同时定义 DCVS 诊断数组。生产 pmap 和缓存路径未改动。

Run 85 的 macOS 主机回归和全部驱动编译通过，最终内核链接缺少新上游引用的 `native_pmap_user_mappings` 与 `native_gpu_dcvs`。采用 [DroidVM 的真实 pmap 实现](https://github.com/Droid-VM/macOS-DroidVM/blob/208225c6a19178224119ac262a99c1e51e30fd22/patches/xnu-12377/0007-native_pmap_user_mappings-user-mappings-of-a-managed.patch)，适配当前 `xnu-10063.141.1`，仅在非 PPL 内核启用：持有 PVH 锁遍历 CPU 用户映射，跳过内核和 IOMMU 映射，不修改页表。实际函数的 GCC/Clang ASan/UBSan 回归覆盖空表、单项、链表、无效页、可选输出及锁配对。A830 板级在 HFI 性能请求确认后写入 `native_gpu_dcvs[1]`；`[0]` 保持零，明确没有启用动态调频器。后续须通过生产重链接。

Run 86 的主机回归、XNU/A830 编译和预链接通过。Metal 阶段在 Mesa 补丁应用处停止：提交背压补丁与上游 GMEM 补丁附带的提交计时修改重叠。现将背压补丁放到序列末尾，保留计时并重新适配；12 个补丁完整应用和反向还原锁定源码检查通过，实际函数的背压/计时回归通过。后续用户态构建复用 Run 86 的内核和配对 Data，下载后核对 UUID，仅重取固定的两个原始信任模块。

Run 87 复用 Run 86 内核并通过配对检查，iOS Turnip 和新的 Metal bridge 均已编译成功。插件编译被 `patchFramebufferBranch` 的未使用函数警告阻止：调用仅在 arm64e/iPadOS 27 路径，定义缺少相同保护。现补齐 `__arm64e__` 条件；构建脚本在 Rust LTO 前检查插件、frontend 和 probe daemon 的实际语法，复用同一组编译参数。生产编译继续保留全部告警检查。

Run 88 的生产 iOS Turnip、Metal bridge、插件/daemon 编译及签名、Data 安装通过。主机验证在纹理堆耗尽准备阶段失败：新上游会在自动堆满后返回独立纹理，旧夹具错误等待 nil。夹具改按堆占用停止增长识别回退，并检查独立纹理不会释放堆空间；原有 buffer/texture/view 复用和旧行为对照断言保留，单独重跑主机验证。生产代码不变。

本地 `out/oneplus13t/boot/metal-run-88/boot.img` 已封装，100376576 字节，SHA-256 `94e52bfec0fa7e82b7fee4f67ce8b8883ffe7011b09c10d552bbeffd52d215a9`。内核与 Run 86 相同，Data UUID `E50A9074-8440-4F63-A08C-1E8A188CEFB9`、原始/owner trust、强 GPU/pmap/DCVS 符号、GFX UEFI、Android v4 与 FAT 内容和参数回读通过。尚未执行本轮手机启动；主机堆复用检查仍待重跑。

[Run 89](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41219310884) 已成功完成主机复核：实际 frontend/Rust 的 buffer/texture/view aliasing、保留旧对象后的复用、重复释放、placement offset 与非堆对照全部通过；移除 alias 转发的旧行为对照按预期失败。该轮只修改夹具、工作流及记录，生产代码与 Run 88 一致。日志保存于 `out/oneplus13t/actions/metal-run-88/logs/heap-recheck-run89.log`。实际 iOS 插件的 `NBDeviceMethods.gpuCoreCount` 位于 `0x389cc`，指令为 `mov w0, #6; ret`；内核的 OPP 选择比较常量为 389000001，对应最高 389 MHz。镜像可供下一次设备测试，持续 60 FPS、六 SP 同时活跃、实际频率与热稳定性尚未测量。

## Run 88 临时启动（2026-11-01 02:09，Asia/Shanghai）

用户确认 fastboot 已连接并要求测试。镜像重新核对为 100376576 字节，SHA-256 `94e52bfec0fa7e82b7fee4f67ce8b8883ffe7011b09c10d552bbeffd52d215a9`；设备序列号 `3B15BB01BAT00000`，product `sun`，`is-userspace=no`。Windows `fastboot boot` 发送返回 OKAY（2.293 秒），Booting 返回 OKAY（0.336 秒），总耗时 3.052 秒，未刷写分区。日志：`out/oneplus13t/boot/metal-run-88/fastboot-boot-20261101-020921.log`。手机启动画面、389 MHz 请求、提交/完成和呈现帧率待设备观察，当前只确认 bootloader 接受了临时启动。

## Run 88 设备反馈与日志区域修正（2026-11-01）

用户反馈操作正常、明显更流畅，观察到约 60 帧；同时出现屏幕颜色跳变，诊断字母不可见、主要剩下数字，因此 CLK/DISP/CMD 数值无法可靠辨认。该反馈确认 UI 可用和流畅度改善，尚不作为持续帧率、实际频率或全 SP 活动测量。用户图片显示日志带未保持黑底，固定字母消失，仅部分变化数字留下；桌面颜色异常仍需分路径定位。

源码发现新上游 `scanout_opaque` 计算路径和半浮点转换直接覆盖整帧，绕过已有 blit 的日志保留区域。日志自身只重画变化字符，这能解释固定字母被覆盖而变化数字重新出现。`GpuScanoutPresenter.h` 已让两条计算路径按可见行区间提交，保留原有 alpha 和颜色转换；`scanout_host.mm` 增加无保留区、中间保留区、整帧保留区的逐像素和行尾留白检查，并接入现有 macOS 验证脚本。当前仅脚本语法与差异检查通过，实际 macOS 检查和新候选构建待执行。颜色跳变的根因尚未确认。

SYSMEM 对照镜像位于 `out/oneplus13t/boot/metal-run-88-sysmem/boot.img`，100376576 字节，SHA-256 `6add8b1fad817598e7494f16c79dd786b415bcdab6f0e912bc07b876c0c64daf`。从已验证 Run 88 payload 复制，仅给启动参数追加 `sheng-tu-debug=sysmem,nocb` 后重新打包。最终镜像回读确认 kernel、Data、trust cache、ADT、UEFI、shim 和 DTB 与 Run 88 相同。用户确认 fastboot 就绪后，于 02:31 临时启动：Sending 2.293 秒、Booting 0.338 秒均 OKAY，总计 2.946 秒，未刷写分区；颜色和流畅度对照待反馈。日志：`out/oneplus13t/boot/metal-run-88-sysmem/fastboot-boot-20261101-023150.log`。该对照用于区分 GMEM 路径与颜色问题，未包含日志区域修复。

用户随后确认 SYSMEM 对照颜色恢复正常，日志仍与原版一样残缺。滑动主观约 30-60 FPS，下拉控制中心和应用冷启动仍卡顿。该单变量对照把颜色问题缩小到 GMEM 相关路径，尚未确定具体 load/store 或通道交换操作。候选生成器已默认加入 `sheng-tu-debug=sysmem,nocb`，现有 profile 隔离测试验证只出现一次；Run 90 打包也加入该参数。日志修复的用户态正在 Run 90 构建，复用 Run 86 内核，不需要因该运行时参数重新编译。

同一启动内重复测试后，控制中心已无严重卡顿，应用打开/关闭动画仍明显掉帧，用户估计约 20 FPS。这是主观动画观察；日志仍不可读，尚无该场景的提交/完成与呈现耗时记录，不能把剩余瓶颈归因于首次编译或 GPU 频率。

## Run 90 日志修复与 SYSMEM 镜像（2026-11-01）

[Run 90](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41229571660) 完整通过。复用 Run 86 的相同内核，重编译 iOS Turnip、Metal bridge、插件和 daemon，完成签名、Data 安装及主机回归。`logs/scanout.log` 证明实际 frontend/Rust/Vulkan 路径的 BGRA、线性/编码半浮点像素与参考转换一致，中间日志区、整帧保留区和行尾填充区保持原字节；堆复用及移除 alias 转发的旧行为对照也通过。这些像素检查在 macOS/MoltenVK 执行，仍需设备确认日志可读性。

本地镜像：`out/oneplus13t/boot/metal-run-90/boot.img`，100380672 字节，SHA-256 `91cc316ac1edcf151643bf21cda08872b8244caa80a7351a61cbaafd4090f0d4`。打包加入已在设备恢复正常颜色的 `sheng-tu-debug=sysmem,nocb`；该参数只影响运行时配置，不需要重编译内核或 Metal。最终 Android/FAT 回读通过，实际新插件与 Run 88 不同，内核与 Run 86/88 完全相同，Data UUID 为 `E50A9074-8440-4F63-A08C-1E8A188CEFB9`，owner/original trust、已验证 GFX UEFI 和诊断启动参数匹配。保留 Run 88 及其 SYSMEM 对照镜像。Run 90 的设备日志和应用动画测量待测试。

用户确认手机回到 Windows fastboot；03:02 的 Run 90 临时启动发送 2.287 秒、Booting 0.337 秒均 OKAY，总计 2.971 秒，未刷写分区。日志：`out/oneplus13t/boot/metal-run-90/fastboot-boot-20261101-030211.log`。颜色、日志可读性和应用动画的 CLK/CMD/DISP 数值等待设备反馈。


## Run 90 实机读数与下一轮性能候选（2026-11-01）

用户确认 Run 90 颜色正常、日志完整。滑动时 CLK 请求 389 MHz、busy=1，SPactive=?/6；CMD 提交/完成持续增加，bad=0。呈现约 28-40 FPS，G 总耗时约 20-50 ms，CPU copy 频率为 0，日志刷新约 0-5 ms / 4 Hz。`M map=3/5129` 的命中数继续增至约 6000，映射数仍为 3，当前没有逐帧重新映射证据。`E=6/e00002d6` 对应 WaitFence 的 Timeout，包含正常轮询未完成，不能据此判定 GPU 卡死。busy 是布尔忙闲值，不是活跃 SP 数；G 耗时包括 offer 到完成交接，不能当作纯 GPU shader 时间。

同步 UniXNU main `04b4e55`，合并点为 `875ac19`。AdrenoMetal 更新到 `fc5ca0b`：诊断采样改为显式开启，避免默认每 2 ms 暂停渲染线程；保留 A830 的六 SP、堆复用和日志带修复。配合 UniXNU 图形分支 `02f8cdd` 的 Turnip 诊断开关及 SYSMEM 非 lazy 内存，减少渲染线程临时分配 40-112 MiB 附件的机会。上游构建脚本引用的 0023/0024 补丁在该 AdrenoMetal 提交中缺失，本地补齐现有 QoS 函数的 iOS 条件以及 stage/allocation 追踪开关，并加入真实 runtime 的开/关和完成回调 QoS 检查。没有引入 method-17 或 A7xx 双环抢占寄存器。

参考 [sheng](https://github.com/UniXNU/UniXNU-sheng) 的已运行 GPU 桌面和软件刷新配置，以及 [zeta](https://github.com/none24smu/UniXNU-zeta#graphics-runtime-and-contiguous-allocation-stalls) 的分配/提交背压记录。zeta 仍报告画面及性能问题；[hummer](https://github.com/2426120557/UniXNU-hummer) 的同款 A830 尚未提供完整 Metal 桌面验证。A830 继续使用本机原厂 OPP，启动请求从 389 MHz 提至 525 MHz，并同步使用原表电压/依赖投票和 bandwidth index 4。

Metal 候选将软件 vsync 请求设为 120 Hz，保留 CPU 基线的 60 Hz；关闭昂贵的运行时追踪但保留现有 4 Hz 屏幕状态栏。面板仍继承固件 DSI 模式，没有改写面板时序或伪造硬件 vblank。120 Hz 软件请求尚不代表 120 FPS 或面板 120 Hz。用户要求构建、下载 boot 后等待其返回，本轮不操作手机；新频率、功耗、实际帧率和热稳定性留待测试。

[Run 91](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41234063029) 已启动完整内核与用户态构建。CI 提交 `5b11f85` 的纯源码包包含 7 个仓库、66 项，253337 字节，SHA-256 `7cb596187eca02ad044dce1b4454817cea74379610be9cf5b681416af01d9685`。本地 24 个 runtime / 12 个 Mesa 补丁的精确应用和还原通过；配置隔离、525 MHz 全 speed-bin 投票、提交背压回归通过。

新增本地实际显示代码回归覆盖 120 Hz 的定时器、固定刷新属性和通知，原 60 Hz、空闲/电源暂停及恢复检查保留；Clang 控制台运行时符号检查与 ASan/UBSan 显示测试通过。这是 Run 91 源码冻结后的测试扩充，生产代码未变化。完整上游历史核验发现 metal2vulkan `development` 与固定 `624bab39` 分叉，当前分支祖先断言不通过；保留 UniXNU 图形分支仍指定的固定版本，并独立通过全部 24 个补丁的精确源码还原检查。

## Metal 分支与 main 同步（2026-11-01）

按用户要求核对 `codex/a830-metal-20261028`：合并前分支独有 33 个提交，main 独有 3 个提交。使用保留父提交的 merge 合入全部历史，保留双方结构化记录中的所有列表项。已有两个 CI 输入文件逐字节来自该远端分支，没有加入新固件输入。A830 工作流沿用 main 的 `metal.yml`，内容与分支 `xnu.yml` 一致；main 的 CPU 基线 `xnu.yml` 保留。后续直接在 main 修改和构建，两个远端分支在本次合并后同步到同一提交。Run 91 使用已固定的原提交继续构建。

## Run 91 构建与本地镜像（2026-11-01）

[Run 91](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41234063029) 于 03:24:26 至 04:21:34（Asia/Shanghai）完成，耗时 57 分 08 秒。完整 XNU/A830 编译及预链接、iOS Turnip/Metal bridge/插件构建、签名和 Data 安装均通过。真实 macOS frontend/Rust 回归确认：完成回调使用 user-interactive QoS；默认不记录 stage/allocation 诊断，单独开启后可读取记录；buffer/texture/view 堆复用通过，删除 alias 转发的旧行为对照按预期失败。逐像素回归覆盖 BGRA、线性/编码半浮点、日志保留区、行尾填充和未知格式拒绝。日志位于 `out/oneplus13t/actions/metal-run-91/logs/`。这些主机测试不代表 A830 实机性能。

下载的 `kernel/kernel.macho` 为 128479232 字节，SHA-256 `22b89a31ce29c4c3aeb1143d688e8ad24cb50b90a2c2b78e49cb52e6c46ad668`，与云端日志一致。实际 `_PaganiGpuBuildStartup` 指令包含 525000001 比较常量，对应最高 525 MHz 的原表选择；生产 iOS 插件包含 QoS 函数导入和 `SHENG_DIAG` 开关。强 GPU 可执行符号和配对 Data UUID `40DDD231-F4AE-4443-818F-8085CB168DBE` 检查通过。

本地镜像为 `out/oneplus13t/boot/metal-run-91/boot.img`，100392960 字节，SHA-256 `c05b470241545b7feb003426c1e236cab289edf02df9bff4d465961fa834588d`。Android v4 与完整 FAT 回读确认配对 kernel/Data、original/owner trust、已测试 GFX UEFI 和启动参数一致，包含 `sheng-vsync=120`、`sheng-gpu-sample=0`、`sheng-tu-debug=sysmem,nocb`，未开启 `sheng-diag=1`。CPU 基线配置保持原值，旧镜像保留。

本轮按要求停在本地镜像完成处，没有操作手机。525 MHz 请求是否被硬件确认、实际帧率、面板刷新率、功耗和热稳定性均待用户返回后测试；未把软件 120 Hz 配置记录为已达到 120 FPS。分支合并点为 `1f0c4a4`，双方历史均可达，合并后的两个分支文档 CI 均通过；本次最终记录在 main 提交后同步两端，后续直接使用 main。


## Run 91 临时启动（2026-11-01 20:49，Asia/Shanghai）

用户返回并明确要求 fastboot 测试。重新核对镜像为 100392960 字节、SHA-256 `c05b470241545b7feb003426c1e236cab289edf02df9bff4d465961fa834588d`；设备 `3B15BB01BAT00000`、product `sun`、`is-userspace=no`。Windows `fastboot boot` 的 Sending 2.293 秒、Booting 0.337 秒均返回 OKAY，总计 3.275 秒，未刷写分区。日志：`out/oneplus13t/boot/metal-run-91/fastboot-boot-20261101-204948.log`。随后用户确认进入桌面、颜色正常，帧率仍约 40 多 FPS。屏幕读数为 `CLK req=525Mhz busy=0 SPactive=?/6`、`API n=29493（增加）m=7 err=00000000 E=6/e00002d6`、`CMD s=4547 c=4547 poll=5695 bad=0 P=2099/0`、`DISP G=40fps/20.1 C=0.0/259.4 O=0.2 4Hz`。525 MHz 是请求值；busy=0 是单次采样，不能据此判断负载瓶颈。当前提交数与完成数相等，未报告提交或 presenter 失败。`E` 保留最近一次非零方法返回，`m=7 err=0` 表示最近方法成功；该快照不能证明当前存在 GPU 故障。`G` 的 20.1 ms 包含呈现交接，尚未分离 GPU 执行、唤醒和等待耗时。面板实际刷新率、持续帧率与热稳定性仍未测量。


## 同步 main 与呈现耗时拆分（2026-11-01）

按用户要求同步 UniXNU 上游 main `6790e7c`，合并提交 `888876f` 已推送到主仓 fork。保留本地早期控制台、RAM Data、分区目标和预链接输入处理。Adreno740 更新至 `a9a2cbb`，AdrenoMetal 至 `831a9dc`，同时采用 main 固定的 SMMU/GOP 等依赖。A830 保留 Gen8 上下文、SQE/AQE、计数器和指令包差异；上游 A740 双环抢占在 A830 上明确拒绝。iPadOS 17 不提供新 GPU-role API，使用前台优先级回退。运行时采用上游完整 24 补丁序列，删除已被上游覆盖的本地诊断补丁；12 个 Mesa 补丁含既有提交背压修复，精确应用和逆向还原均通过。

Run 91 的 20.1 ms 是 offer 到完成交接的整段耗时。当前代码仍每帧输出两次进度标记、每五帧逐字符输出 PF 状态，这些输出会调用 IOService 通道。候选将稳定运行期间的输出放到 `SHENG_DIAG` 开关下，保留首帧、首个失败和退出记录。它的性能影响尚未实测。

`FR us` 显示最近一次成功呈现的各段微秒数：`A` 为内核 offer 到交付（含映射），`S` 为先前在途工作的等待，`E` 为导入和命令编码，`Q` 为 commit 调用，`W` 为完成等待，`G` 为 Metal 运行时提供的 GPU 时间戳差。`G` 与提交/等待区间可能重叠，不能与前五项相加。没有时间戳时 `G=?`；MoltenVK 等主机驱动可能使用主机时钟推算，不能据此证明 A830 shader 耗时。各段快照近似读取，不保证状态行采样时来自同一帧。`VSYNC SW=实测/请求Hz late=累计次数` 记录软件通知，不代表面板 TE/vblank。

完成消息可选附带计时数据；旧内核返回长度不支持时只探测一次并退回原格式。内核先校验长度、保留位、进程和序号；失败帧不覆盖成功帧计时。没有新增逐帧内核调用。保留 525 MHz 原厂 OPP、120 Hz 软件请求和 SYSMEM 颜色修复。主机 SMMU/GMU、所有权/兼容协议、计时字段、状态行边界、控制台像素保留、60/120 Hz 定时器及提交背压回归通过；真实 Metal host 路径和生产编译将在云端验证。新镜像实测后再判断耗时集中于 A/S/E/Q/W/G 哪一段。

main 工作流第 1 次构建（41312075987）在主机 user-client 测试链接时发现缺少 `native_adreno_now_us`。生产 `NativeAdrenoPublish.cpp` 已实现该函数；Linux 的弱符号规则掩盖了测试替身缺项。给现有测试接入同一个模拟时钟后，完整 Clang/ASan/UBSan A830 回归通过。此修正只影响测试，将重新执行完整构建。

面板控制边界再次核对：`UEFI-Pagani_SM8750/Platforms/OnePlus/oneplus13tPkg/oneplus13t.dsc` 设置 `USE_CUSTOM_DISPLAY_DRIVER=0`，选择 `SimpleFbDxe`。该驱动只公布一个 framebuffer 模式，`FrameBufferSetMode` 直接返回成功，没有切换 DSI 时序。`NativeLegacyDisplay::getRefreshAttributes` 与定时器使用 `sheng-vsync` 生成软件刷新信息；`PaganiPanel` 目前实现亮度和电源控制，未实现动态刷新切换。因而当前 120 Hz 请求不能证明物理面板已切到 120 Hz，实际频率仍需 DSI/TE 读数。Run 91 单帧 20.1 ms 交接也超过 120 FPS 的 8.33 ms 预算；先用新分段计时定位呈现耗时，再评估本机面板切换方案。

main 第 2 次构建（41312611105）通过全部主机前置回归、完整内核和预链接、iOS Turnip、Metal bridge、插件/daemon 编译签名及 owner trust 生成。Data 安装因设备脚本仍传递上游已删除的 `--clients` 参数而停止，真实 Metal host 回归尚未运行。已按当前 `add-gpu-plugin-data.py` 接口移除过时参数；插件本身已使用上游客户端发布策略，不再读取旧 clients 文件。后续复用本次匹配的内核和基础 Data，重新构建/安装用户态并执行 host 回归。

[main 第 3 次构建](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41316345393) 于 22:28:12 至 23:02:04（Asia/Shanghai）成功完成。源码提交为 `d7dbaa020d64f730737e7b78ee61bec81aef2cc5`；生产内核源码与第 2 次构建相同，复用其内核和基础 Data，重新完成 iOS Turnip/Metal/plugin、签名、owner trust 和 Data 安装。真实 macOS frontend/Rust 回归通过堆复用与旧行为对照、回调 QoS、诊断开关、BGRA/线性及编码半浮点逐像素比较、日志区和行尾留白保留。`scanout_host.mm` 同时通过计时重置、40 字节完成消息、旧内核 16 字节回退只探测一次、真实错误保留和稳定帧标记关闭断言；编译保留断言并使用本轮 `NativeMobileDisplay` 头文件。日志位于 `out/oneplus13t/actions/metal-main-3/logs/`。

本地镜像为 `out/oneplus13t/boot/metal-main-3/boot.img`，100409344 字节，SHA-256 `292ea3ca0fdab1d3c71e6e5fd39e5fce22130afcc27fa17d9bd23c5fd1202cbd`。内核 SHA-256 `e286ea49dfd3b97fa1d84abd2f788af3ce04ba70db2de9f3afbd7ffe1a3572a5` 与第 2 次构建一致，配对 Data UUID 为 `6FC4EA70-B24F-44E4-8394-ABDAB0CDC877`。实际内核包含强 GPU/计时/VSYNC 符号和新格式字符串；525000001 的 OPP 比较常量、original/owner trust、已测试 GFX UEFI、Android v4 与 FAT 内 kernel/Data/trust 和启动参数回读均通过。保留 `sheng-vsync=120`、`sheng-gpu-sample=0`、`sheng-tu-debug=sysmem,nocb`，未开启 `sheng-diag=1`。

目前新镜像尚未在手机运行。下一次授权临时启动后，在重复滑动和开关同一应用约 10 秒的场景记录 `DISP`、`FR us`、`VSYNC SW` 与 `CMD`，对照 Run 91 的约 40 FPS / 20.1 ms。当前证据还不能说明已达到 120 FPS；物理刷新率、GPU 实际频率和持续热稳定性仍待测量。


## Main Metal run 3 临时启动（2026-11-01 23:26，Asia/Shanghai）

用户确认手机回到 Windows bootloader fastboot，并要求现在测试。重新核对镜像为 100409344 字节，SHA-256 `292ea3ca0fdab1d3c71e6e5fd39e5fce22130afcc27fa17d9bd23c5fd1202cbd`；目标为 `3B15BB01BAT00000`、product `sun`、`is-userspace=no`。Windows `fastboot boot` 的 Sending 2.293 秒、Booting 0.337 秒均返回 OKAY，总计 3.026 秒，未刷写分区。日志为 `out/oneplus13t/boot/metal-main-3/fastboot-boot-20261101-232638.log`。目前只确认 bootloader 接受临时启动；已请求桌面/颜色/诊断文字结果，以及约 10 秒重复操作期间的 `DISP`、`FR us`、`VSYNC SW` 和 `CMD`。新镜像的启动和帧率尚待用户观察。


## 当前进度汇总与暂停修复（2026-11-01）

用户确认 main Metal run 3 已进入桌面，颜色和底部诊断文字正常；相较 Run 91 主观感觉稍微更流畅。用户报告 VSYNC 读数均为 0，未提供整行原始文字、`FR us`、`DISP`、`CMD` 的本轮数值或量化帧率。这里保留原始观察，不把零读数解释为面板没有刷新，也不把主观改善换算为 FPS。

当前已完成上游 main/Adreno 整合、A830 Gen8 兼容、稳定帧日志开销削减、分段计时及软件 VSYNC 计数，以及完整生产构建、真实 Metal 主机回归、镜像回读和一次授权临时启动。当前镜像仍为 `metal-main-3/boot.img`，SHA-256 `292ea3ca0fdab1d3c71e6e5fd39e5fce22130afcc27fa17d9bd23c5fd1202cbd`。上一轮 Run 91 的约 40 FPS / 20.1 ms 是已有量化基线；本轮提升幅度尚未量化。

尚未解决或验证的事项包括：VSYNC 零读数的原因、帧耗时主要集中在哪一段、持续 120 FPS、物理面板刷新切换、GPU 实际频率/活跃 SP 数及热稳定性。现有 120 Hz 配置仍是软件通知请求。按用户要求停止后续修复、构建和手机操作，本次只整理记录并保存源码进度。

云端保存沿用设备仓库 main：提交 `d7dbaa0` 的七仓库纯源码快照，逐字节覆盖当前六个关联源码工作区的全部 tracked diff 和新增文件；设备源码及后续记录直接提交。另将 UEFI 的 5 个源码/文档改动保存为 `.ci-inputs/uefi-pagani-progress.patch`，基于 `50b7313f40684aa25481cd109d7f48b9a50663fa`，包含 GFX 映射和可选只读探针；临时 index 的完整应用、生成树比对和逆向检查均通过，没有改写 UEFI 工作区或 index。该补丁不含固件镜像、运行 DTB 或密钥；当前 Metal CI 输入保持原样。各共享仓库的本地改动仍未分别提交，但已在云端源码快照中保存，未向上游组件仓库推送。


## 再次同步上游源码（2026-11-02）

用户要求重新检查并拉取上游最新代码。本地 UniXNU 已合并上游 main `04573c5`，合并提交 `9d81780ae6ee149ad1a946eb423e0acdc21fdf7c`，新增 9 个上游提交。主仓锁定的 XnuPrelink 更新到 `b1888c1`，其源码树与上游 main 的合并提交 `2b39ff7` 一致。Adreno740 `a9a2cbb`、AdrenoMetal `831a9dc`、AdrenoFirmware `20ad3d7` 与重新获取的各自 main 相同，无新增组件提交。

新增内容包括 iPadOS 27 启动导入和绝对适配分支修复、运行时 Data/trust/addon 输入准备、预链接退化检查、固件预检参数/设备路径传递，以及按内容刷新构建树脚本。恢复本地 A830 修改时，Metal 构建脚本出现参数与 replay 分支冲突；合并后保留 `--chip a830`、六 SP、A830 跳过 A740 replay 和提前语法检查，并接入上游 `--no-replay`。其他 16 个受本地修改或新增、且不与上游重叠的文件逐字节保留，原暂存边界恢复，备份 stash 保留。

XnuPrelink 的 62 项测试、运行时输入 4 项、参考内核缓存 4 项全部通过；核心 CLI 10 项测试中 9 项通过，1 项因本机没有 lzfse 工具跳过。实际 Metal 构建脚本的参数/replay/六 SP/语法预检调度在 8 种组合下通过断言检查，未调用编译器；15 个变更 Python 文件语法解析和差异检查通过。此轮只同步本地源码，未推送、未构建新镜像、未操作手机，也未把 OnePlus 13T 配置切到 iPadOS 27。此前 main-3 的构建和实机结果仍只对应原冻结源码。


## 全部本地源码分别发布（2026-11-02）

用户要求将所有本地仓库更改推送到云端，再只读研究 UniXNU 组织 GPU 更新，暂不修改代码。已将现有源码分别提交并推送：主仓 `7422fe1`、SM8750 common `669bcee`、Pagani drivers `d7cbac3`、UEFI `1d3ab3bc`；三个新建个人 fork 的 `a830-sm8750` 分支分别为 Adreno740 `1baf6d3`、AdrenoMetal `403e69e`、AdrenoFirmware `505d0a1`。UEFI 保持私有，没有向 UniXNU 上游推送或创建 PR。主仓更新三个 GPU 子模块的个人 fork 地址及提交引用，设备更新 SoC feed 和 Pagani 子模块引用；这些是发布已有源码所需的元数据。

提交前后的 118 个原有源码/文档文件逐字节一致，随后仅补充发布记录。没有新增运行逻辑、触发新内核构建或操作手机。DarwinBoot 中的 Python `__pycache__` 属于本机测试缓存，不上传；构建产物、固件二进制和本地私有配置保持原处理方式。本次直接发布不替换 main-3 的冻结输入及实机记录，不能据此扩大之前的硬件验证结论。

## A830 iPadOS 17 GPU 三项适配（2026-11-03）

将上游共享着色器缓存、Metal 资源接口与编译器修复、帧诊断适配到现有 A830 / iPadOS 17（21H461）。同 UID 进程可复用带版本标识的不可变缓存；沙箱拒绝共享目录时回退到原有容器目录。编译器保留特化链接名称，共享大型索引常量表；前端补齐资源分配大小等接口，同时保留 heap alias 所有权、调用方请求的多重采样和 A830 六 SP 配置。

帧记录通过明确的 ID 连接 Metal 命令、runtime/Vulkan 提交、内核 fence 和 scanout 请求。完成后的 IOSurface 采样保留格式与颜色元数据；实际 NativeMobileDisplay presenter 从已完成的 GPU scanout 映射采样，保留现有诊断叠层。每个生产者和阶段最多保存三份采样，间隔至少 30 秒；第三阶段 BGRX 网格最多为 64×64，不能据此确认硬件锁存时刻。

诊断默认关闭。启用 `sheng-gpu-trace=1 sheng-gpu-pixels=1` 后，板级代码在 GPU 启动 180 秒后导出一次 `/private/var/root/gpu.trace.bin` 和 `gpu.pixels.bin`；`pagani-gpu-export` 可设置 1 至 3600 秒，0 关闭导出。文件采用排他创建和 0600 权限，写入或关闭失败会记录日志。RAM Data 随重启丢失，须在同一次启动中取出文件，再运行 `scripts/decode-gpu-trace.py` 解码。NativeUfs 继续只读。

本地检查已通过：原有 A830 ring、CP、IRQ、GMU、内存、上下文与 user-client 回归；缓存目录回退与并发导入；有界追踪存储、ABI 和解码；presenter 所有权、失败完成排除、原始像素采样、映射边界与限频；RAM Data 部分写入及错误路径；现有提交背压的正反对照。26 个 translator 补丁及完整 Mesa 补丁序列均可应用到固定版本。

[Metal run 5](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41480595247) 使用设备 `9d1b88b` 发布的七仓库源码引用，重新编译完整内核，没有复用旧内核。macOS 基础检查、XNU 编译和预链接已通过。Metal 阶段在 Rust 桥接编译时发现四个 heap alias 导出重复定义；现已删除新增的重复实现和声明，原有四个函数与此前可用版本逐字一致，全部 170 个 C 导出名均唯一。源码修复为 AdrenoMetal `a4aa33c`，主仓引用为 `4b610e1`；Adreno740 `c61a603` 和 Pagani drivers `f501737` 保持不变。

Run 5 产物已下载到 `out/oneplus13t/actions/metal-main-5/`。新内核为 128503808 字节，包含追踪快照、像素快照及板级导出符号；内核、配置和基础 RAM Data 的 UUID 均为 `74E4C2F4-1B15-4EB5-8477-FFC6DB383C3E`，没有部分生成的 Metal Data。修复仅涉及用户态桥接，下一轮复用这个新内核和配套基础 Data，重新构建 Metal/Turnip 并运行完整主机回归。本轮未操作手机，实际兼容性、帧率与缓存收益尚未测量。


[Metal run 6](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41489269223) 已通过 A830 Metal/Turnip 生产构建、签名及 Data 打包；其内核和基础 Data 与 Run 5 逐字节一致。实际 macOS 回归已通过 heap 所有权与复用、旧代码反例、QoS、诊断开关、半浮点与 BGRA scanout 像素检查。新增接口用例在 normal 模式异常结束，stdout/stderr 均为空，当前日志不足以确定原因。主机检查现记录退出码，启用已有崩溃探针，并在信号退出后用 LLDB 获取线程回溯；独立编译器用例提前执行。成功、断言失败和信号退出三条报告路径已用实际脚本片段验证。下一轮只验证这组已完成的产物，不重建生产驱动。


[Metal run 7](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41497593374) 的两项编译器回归均通过；接口进程以 `-11` 退出。LLDB 将崩溃定位到 `AppleParavirtGPUMetalIOGPUFamily`，调用链为 MoltenVK 1.4.2 共享纹理绑定时的 CPU 上传，尚未运行到 viewport 用例。主机接口测试现设置 `MVK_CONFIG_USE_MTLHEAP=0`，改用 MoltenVK 普通资源分配；这个兼容性假设等待下一轮 CI 验证。所有像素断言保留，生产 A830/iPadOS 17 源码与产物不变。


[Metal run 8](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41502995541) 于 2026-11-03 03:16（Asia/Shanghai）全部成功。A830 基础、共享缓存、有界追踪、RAM Data 导出和完成帧采样检查均通过；真实 macOS 回归通过两项编译器用例、heap 复用与旧代码反例、QoS／诊断开关、半浮点与 BGRA scanout 像素，以及 normal／single 两种接口模式的资源、swizzle、viewport、mip／slice 拷贝、回调和队列复用检查。关闭测试进程的 MoltenVK placement heap 后，共享纹理 CPU 上传不再触发 AppleParavirt 崩溃。相同配置已同步到另一个接口测试入口；其 Python 语法和配置一致性检查通过，未重复执行整个扩展 frontend 套件。

本轮冻结输入为设备提交 `d414fff` 中的纯源码包，包含主仓 `c6fe84d`、Adreno740 `c61a603`、AdrenoMetal `a4aa33c`、Pagani drivers `f501737`。完整 XNU／预链接已在 Run 5 重新构建，生产 Metal／Turnip、签名和 Data 已在 Run 6 完成；Run 8 复用并验证这组配套产物。目标保持 A830 六 SP、iPadOS 17（21H461），诊断默认关闭，调用方多重采样请求保持原样。

云端产物为 `oneplus13t-metal-8`，artifact ID `13171172812`，压缩包 110162524 字节。下载本轮复核副本时，GitHub 存储返回 `503 Egress is over the account limit`；本地已经保存并校验同一组 Run 6 生产产物，位于 `out/oneplus13t/actions/metal-main-6/`。本轮未制作新 boot.img，也未启动或刷写手机。实际缓存收益、系统兼容性和帧率仍待实机验证；诊断快照写入 RAM Data，重启即丢失。


## Main Metal run 8 重新下载与临时启动（2026-11-04）

用户确认 fastboot 已连接，并明确授权下载后直接测试。Run 8 产物重新下载成功，ZIP SHA-256 与 GitHub artifact digest `a9f9d0c56359cb8eeb20598316401c0b040dee8da8a162f60bfc7597ca8e4872` 一致；新下载的内核、Metal Data 和 owner trust 与此前 Run 6 生产输入逐字节相同。使用同一 Data UUID `74E4C2F4-1B15-4EB5-8477-FFC6DB383C3E`，重新生成 ADT 和 176 MiB FAT 载荷，并复用 main-3 实机验证过的 UEFI／stock DTB。启动参数与 main-3 完全一致，诊断追踪继续默认关闭。

镜像为 `out/oneplus13t/boot/metal-main-8/boot.img`，100446208 字节，SHA-256 `b74d9ddd0e1443317038d38c7d8415d049fda65046b70efcb24c3a2d4d95b101`。FAT 内核／Data／trust 和启动参数回读、Android v4 gzip／UEFI／DTB／内嵌载荷逐字节回读均通过，Android ramdisk 为零。

首次尝试前确认设备为 `3B15BB01BAT00000`、product `sun`、`is-userspace=no`。16:24:27 的 `fastboot boot` 在 Sending 阶段返回 `Write to device failed in SendBuffer() (no link)`，未执行到 Booting；日志为 `out/oneplus13t/boot/metal-main-8/fastboot-boot-20261104-162427.log`。随后设备仍可枚举，但 `getvar product` 在 10 秒后超时；Windows 未遗留 fastboot 进程。已请用户重新连接 USB 并保持 fastboot，等待重试。未刷写分区，也没有本轮 XNU 启动或 GPU 实机结果。

用户重新插拔 USB 并确认仍在 fastboot 后，`getvar product` 再次在 10 秒后超时。Windows 将同一序列号识别为 `Android Bootloader Interface`，驱动状态为 `OK`，没有遗留 fastboot 进程占用；设备可枚举但命令通道仍无响应。已请用户重启手机并重新进入 fastboot，再继续临时启动。

用户重启手机并重新进入 fastboot 后，命令通信恢复：`product=sun`、`is-userspace=no` 均正常返回。16:36:11 重试同一已校验镜像，Sending 2.296 秒和 Booting 0.336 秒均返回 `OKAY`，总计 2.985 秒；未刷写任何分区。日志为 `out/oneplus13t/boot/metal-main-8/fastboot-boot-20261104-163611.log`。当前确认 bootloader 已接受临时启动，已请求用户确认桌面、颜色和诊断文字；系统及 GPU 运行结果等待观察。

用户随后确认：“已进入桌面，颜色和文字正常”。这项观察确认本轮系统进入桌面、颜色正常且底部诊断文字可读；尚未提供 GPU 提交／完成计数、帧率或帧耗时，不能据此量化性能提升。共享缓存收益和追踪导出也尚未在手机上验证。

## 合入 OnePlus13T 公开源码候选（2026-11-04）

来源为 Shad0w23333/UniXNU-OnePlus13T 的 3c514bc 快照。独立 Adreno830 放入现有组件仓库，复用当前 Metal 前端，并补回帧追踪、像素采集、两种完成消息和状态栏布局兼容。合入显示映射 LRU、软件节拍/可选 TE 与翻页、CPU 调频、电池及实验外设驱动，以及手机界面相关的内核补丁。CPU 默认启用热约束 governor 2，电池默认读取；其余实验硬件仍由启动参数启用。

保留本机固件摘要、256 GB 分区 LBA 44928768..61705983、4 GiB 内存窗和现有内嵌 payload。没有采用作者的 512 GB 分区布局。公开快照没有 Metal 组件源码及手机 Data seed，本次不能复现作者的整套用户态。

93 个 XNU 补丁在原始源码上依序应用成功。实际 presenter 的归属、完成、映射失败回退、关闭释放、状态栏与旧 Metal 协议测试通过；实际显示 timer 生命周期、C 编译选项和控制台无运行库调用检查通过。macOS 完整编译和新镜像实机结果待补。本次没有启动或刷写新镜像。


## Main Metal run 36 打包与临时启动（2026-11-05）

Run 36 的完整 XNU 编译、最终链接和预链接、49 项 A830 专项检查、XNU 补丁检查、Metal/Turnip 生产构建及主机回归均已通过。使用这一轮的内核、Metal Data 和 owner trust 生成 ADT 与 176 MiB FAT 载荷，保留 Run 36 的启动参数，并复用 main-8 实机验证过且哈希一致的 UEFI 和 stock DTB。

镜像为 `out/oneplus13t/boot/metal-main-36/boot.img`，101068800 字节，SHA-256 `2e63a59c40ab15a8362dbdebcb953e738811f9319dad855e75b90bee453ca2fc`。配对 Data UUID 为 `206A0FD5-5786-4BFD-8E77-9DE49EFFC6C2`。内核哈希、完整 Data 校验、信任包结构、FAT 内核/Data/trust 与启动参数回读，以及最终 Android v4 gzip/UEFI/DTB/内嵌载荷逐字节回读全部通过；Android ramdisk 为零。

用户明确授权打包后测试，设备确认为 `3B15BB01BAT00000`、`product=sun`、`is-userspace=no`。19:22:38（Asia/Shanghai）执行临时启动，Sending 2.312 秒、Booting 0.336 秒均返回 `OKAY`，总耗时 3.145 秒，未刷写任何分区。日志为 `out/oneplus13t/boot/metal-main-36/fastboot-boot-20261105-192238.log`。当前确认 bootloader 接受临时启动；桌面、颜色、触摸及 GPU 运行情况等待手机画面反馈。

用户随后确认：“已进入桌面”，并反馈应用内滑动主观上接近 120 帧、流畅度明显改善，应用冷启动和桌面滑动仍会掉帧。用户目前对 GPU 状态满意。这些反馈确认桌面启动与交互体验；“接近 120 帧”是主观感受，尚无逐帧统计、长期稳定性和热功耗测量。

以本次 Run 36 为 `archive` 留档基线。设备源码、既有组件引用、源码补丁包 `.ci-inputs/oneplus13t-integrated-sources-20261105-v19.tar.gz` 及构建/实机记录保留在该分支；内核、Data、trust 和 boot.img 保留在上述本地产物目录，云端产物见 Run 36。分支留档不延长 GitHub Actions 产物的保留期限。


## Main Metal run 40 测试镜像（2026-11-07）

用户要求继续排错直到生成新测试 boot，并保留手动实机测试。[Run 39](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42276555172) 完成新内核的编译、最终链接、预链接、A830 集成回归和导入 XNU 补丁检查。Metal 前端随后因共享诊断安装函数缺少生产调用而触发严格警告失败；修复将调用接入既有诊断开关和单次初始化保护，并加入钩子链/ABI 兼容性回归。

[Run 40](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42281947375) 成功完成基线测试、Metal/Turnip 与 Wi-Fi 认证服务构建、4 KiB 签名、Data/trust 打包和 Metal 主机回归。它使用新 runner，复用未改动的 Run 39 内核和基础 Data。队列优先级回收、完成回调 QoS、诊断启用、堆别名与保留引用复用、重复释放、scanout 格式转换、两项编译器回归及两种接口模式均通过；接口测试沿用 `MVK_CONFIG_USE_MTLHEAP=0`，不证明 MoltenVK 原生 placement-heap 的共享纹理写入行为，也不证明手机 GPU 性能。

构建来源为设备 `34c5b41388474c1dc3ed95e09b44258fa71f9e48`，源码包为 `.ci-inputs/oneplus13t-integrated-sources-20261107-v23.tar.gz`，SHA-256 `6e7e2951e48ce5e02a80524a3c9b553a5679f212cb8cdf2ac72b4d67217b1469`。七个源码仓库的适配保存在该源码包中。用户提供的 Peach `bdwlan.elf` 和 `regdb.bin` 通过明确授权的 `PAGANI_WIFI_FIRMWARE_B64` Actions Secret 恢复，并按 `scripts/data/pkx110-wifi-firmware.json` 的大小和哈希校验；原文件未提交源码仓库。

产物为 `oneplus13t-metal-40`，下载至 `/mnt/wsl/unixnu-build/artifacts/actions-run40/`，设备工作区入口为 `out/oneplus13t/actions/metal-main-40/`。配对 Data UUID 为 `2304AA7E-6191-4545-AB56-9019C278750F`。

| 产物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `kernel/kernel.macho` | 129572864 | `a133bbbfbb95c186da781f098dd837b314281326f45e88f566de611693d521d9` |
| `metal/data.dbrdisk` | 38823328 | `9ddf21f31cb9d4f17b8405ac92839d5f0f1cd5a8b93f2909cf9564271663d928` |
| `metal/owner-trust.bundle` | 61504 | `8526cf998811e19b107e41f2b061bf0b539e41df3f9c1aa6043c8a0e24b92f11` |
| `out/oneplus13t/boot/metal-main-40/boot.img` | 102129664 | `8260ed42c46af4f909693361f012fbbfc008a072f502e5d7de0a7e1480d6485f` |

Data 解包后的逻辑大小为 1 GiB，SHA-256 `fd4b9bf3f3c7e3e281f1ef70a75de9c8c1d1df1516d236b6ee68d8fd8008dc08`。本地检查确认逻辑与编码哈希、内核/config/seed UUID、三个 Metal 与两个 Wi-Fi CDHash、排序后的 owner trust 均一致，两个原始 Apple trust 模块重组后的哈希保持 `7416ca4f8377146626bb284e2133c76bee6cb4e3ee0af5d648b186235a7323a7`。Data 记录包含两个 Peach 固件文件；launchd 缓存保留原有 561 项并加入认证服务，图标服务启用。

封装复用 Run 36 已测 UEFI（`ec397f5f4646a43fa2e9a6bf6372efd3010facf181e311f3a13df600a9cfac07`）和 stock DTB（`c63c09d164e7ed488157e76abea05a0b8a479887e981c78e6b0666502b48c1ff`），生成 176 MiB FAT 载荷。实际命令为 `PATH=/mnt/wsl/unixnu-build/workspace/rootfs/usr/bin:$PATH python3 out/oneplus13t/ci/package-integrated.py 40`（设备仓目录），打包日志为 `out/oneplus13t/boot/metal-main-40/packaging.log`。FAT 中的内核、Data、trust 与输入逐字节一致，启动参数回读通过；Android v4 的 gzip、BootShim、UEFI、DTB 和整个内嵌载荷回读通过，Android ramdisk 为零。

镜像保持 A830/iPadOS 17.7.11、`sysmem,nocb`、4 GiB 内存窗、CPU governor 2 和原有外设开关。`pagani-wifi` 缺省为关闭，新栈和固件的实机验证仍需按驱动阶段启用。未临时启动或刷写手机；基本启动、触控、图标、GPU 帧时间及 Wi-Fi 连接结果留待用户手动验证。下载后构建卷约使用 22 GiB，D 盘 VHDX 为 31,545,360,384 字节，未达到 80 GB 清理阈值。


后续临时启动（2026-11-07 04:44:51，Asia/Shanghai）：用户确认 fastboot 已连接并授权测试。重新核对镜像 SHA-256 与打包记录一致，目标为 `3B15BB01BAT00000`、`product=sun`、`is-userspace=no`。对上述同一镜像执行 `fastboot boot`，Sending 2.330 秒、Booting 0.337 秒均返回 `OKAY`，总计 3.045 秒，未刷写分区。日志为 `out/oneplus13t/boot/metal-main-40/fastboot-boot-20261107-044451.log`。当前仅确认 bootloader 接受临时启动；系统、画面、触控和滑动结果等待用户观察。


## 2026-11-07 Run 41：Wi-Fi、USB 与灭屏候选

Run 40 的后续用户观察已确认桌面、应用内显示和亮灭屏可以工作，但桌面掉帧、小组件黑白、冷启动白屏及灭屏日志残留仍存在。新候选源码为设备提交 `38ba795cf49fff3adc253d9e7d405debf3cbdc99`，源码补丁包 v24 的 SHA-256 为 `c33166d208b8c1ad168730b48b1b38520b66d66d34a24a607e59e629826f1543`。

本轮确定修正了 Wi-Fi 启动参数遗漏和休眠诊断绘制，增加 PKX110 USB 2.0 设备模式。`pagani-wifi=6` 选择完整 Wi-Fi 栈；`pagani-usb=1` 启动设备控制器；ADT 显式提供 `product/wlan`。USB 基类绑定只接受原始 21H461 内核，校验实例尺寸、267 个虚表槽及关键字段指令。新原版预链接组件为 AppleUSBXDCI、AppleUSBDeviceMux、AppleUSBCommon 和 IOUSBDeviceFamily。USB 主机/OTG 与 USB 3 不在本轮实现范围。

完整 Linux 内核编译、最终链接和预链接通过，产物为 `/mnt/wsl/unixnu-build/artifacts/wifi-usb-sleep-20261107/kernel.macho`，128,819,200 字节，SHA-256 `a2dd30c00332094200361fab1f58e0962992e7c5ae51e0ee0450a06c5fa2c2d3`。日志为 `/mnt/wsl/unixnu-build/artifacts/logs/wifi-usb-sleep-20261107-retry2.log`。首次链接的中断接口名称错误已修正；失败后按要求清缓存，重建原始 OS/SystemOS 签名策略输入再重试。该 Linux 内核保留本地 RAM Data UUID，不与 Run 40 的 Data 混用。

实际 BootProgress 渲染器的 ASan/UBSan 检查、USB 时钟/PHY/复位失败与 SMMU 所有权模型、Metal 配置解析、13 个移植记录区域检查均通过。全量 [Run 41](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42299358397) 已成功完成全新内核编译/链接/预链接、49 项 A830 检查（0 失败、0 跳过）、XNU 补丁检查、Metal/Turnip 与 Wi-Fi 服务构建、签名 Data/trust 和 Metal 主机回归。队列优先级、完成回调 QoS、诊断、内存复用、scanout 像素、两项编译器及两种接口模式均通过。接口测试继续使用 `MVK_CONFIG_USE_MTLHEAP=0`；手机 GPU 行为未据此认定通过。设备文档 [CI 42299336750](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42299336750) 也已通过。

产物 `oneplus13t-metal-41`（13546349542）下载至 `/mnt/wsl/unixnu-build/artifacts/actions-run41/`，工作区入口为 `out/oneplus13t/actions/metal-main-41/`。新 Data UUID 为 `1D440C39-B001-43C2-87E4-01F95329BB55`。

| 产物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `kernel/kernel.macho` | 129638400 | `b3f5fced34dbd5a0932ae4a969a694d92b9f74fc36f87ce66ada7bc5aa008b9c` |
| `metal/data.dbrdisk` | 38802848 | `3b9db9f3cbc18f38ac18dd1f59acfa988eef1919714d8fe1e31b57a91a6c802c` |
| `metal/owner-trust.bundle` | 61504 | `6d9cc9a3d4e27b9c95a51f4edf7d5288e641a9af55073800b3e299f2b90325e6` |
| `out/oneplus13t/boot/metal-main-41/boot.img` | 102264832 | `b98238f44254083f1b1601af6ce339b2145acf38e17cc1abdae5d7ec7f09301f` |

本地解包检查确认 Data 的逻辑大小为 1 GiB，SHA-256 `9bae0dfb6c76ebe14cfd25afbec745643d97deef80c0d050d473a66dce901eee`。内核、config、seed UUID 一致；三个 Metal 和两个 Wi-Fi CDHash 与 owner trust 一致，两个原始 Apple trust 模块重组后的哈希仍为 `7416ca4f8377146626bb284e2133c76bee6cb4e3ee0af5d648b186235a7323a7`。两个 Peach 固件记录与锁定清单一致，launchd 保留原有 561 项。内核中 `pagani_usb_start`、`pagani_wifi_start`、`boot_progress_display_power` 均落在有文件内容的代码段。

在设备仓执行 `PATH=/mnt/wsl/unixnu-build/workspace/rootfs/usr/bin:$PATH python3 out/oneplus13t/ci/package-integrated.py 41` 生成 176 MiB FAT 载荷和 Android v4 镜像，日志为 `out/oneplus13t/boot/metal-main-41/packaging.log`。FAT 内核、Data 和 trust 逐字节回读一致，实际 ADT 含 `product/wlan`，启动参数包含 `pagani-wifi=6 pagani-usb=1`；gzip、BootShim、UEFI、DTB 和内嵌载荷回读通过，Android ramdisk 为零。复用 Run 36 已测 UEFI/stock DTB，旧 Run 40 镜像保留。构建卷约使用 21 GiB，D 盘 VHDX 为 32,921,092,096 字节，低于 80 GB 上限。

桌面截图中的 GPU 160 MHz / 68°C 与 profile 1 的 70°C 进入、60°C 解除降频规则相符，尚未证明它造成全部白屏和掉帧。已有上游双平面纹理、GPU 授权和连续分配退避修复均已核对；LaunchServices 扩展注册仍需运行日志。温控、GPU 启动 profile、SYSMEM 和内存窗保持当前配置。

手动验收依次记录：正常启动与灭屏时全屏黑；Wi-Fi 启动阶段、扫描、关联、DHCP 和断线重连；电脑侧 USB 枚举、USBMux 和重新插拔。再分别观察冷启动、负一屏和小组件，保留对应时间的日志。构建检查不等于这些硬件功能已经通过。本轮未操作手机。

后续临时启动（2026-11-07 21:41:19，Asia/Shanghai）：用户确认 fastboot 已连接并要求测试。核对上述 Run 41 镜像的大小和 SHA-256 一致，目标为 `3B15BB01BAT00000`、`product=sun`、`is-userspace=no`，随后执行 `fastboot boot`。Sending 2.329 秒、Booting 0.336 秒均返回 `OKAY`，总计 3.208 秒，未刷写分区。日志为 `out/oneplus13t/boot/metal-main-41/fastboot-boot-20261107-214119.log`。21:42:37 的只读检查显示设备已退出 fastboot，Windows 未发现 Apple USB 设备或所筛选厂商的 USB 接口；这不能证明系统已进入桌面或 USB 初始化成功。桌面启动、Wi-Fi、USB 和灭屏效果等待用户观察。

Run 41 用户实机反馈（2026-11-07）：已进入桌面。用户更正此前选择后确认灭屏时屏幕全黑，屏幕日志停止更新，重新亮屏后恢复；该项修复通过本次人工观察，不能据此推断后台日志是否停止收集。系统显示充电，电脑仍未识别 USB 设备，USB 数据枚举未通过。Wi-Fi 在控制中心开启后自动熄灭，设置内开关无法开启，尚未进入扫描或连接验收。桌面和负一屏小组件渲染异常、冷启动动画卡顿仍存在。用户保留本次运行，计划灭屏静置半小时至一小时后比较 GPU 表现；目前没有运行证据证明这段时间会持续编译着色器，后续应同时记录温度、频率、忙闲状态和冷/热启动差异。停止继续修改已确认正常的灭屏逻辑；本次反馈后未修改运行代码、重启或替换内核。

## GPU frequency and thermal candidate after Run 41 (2026-11-07)

The user reports smoother composition at 342 MHz and visible desktop slowdown at 160 MHz. The candidate keeps profile 1 startup and enables the existing stepped thermal loop through explicit `pagani-gpu-ttarget=85`. The Metal profile adds `pagani-gpu-maxlevel=9` and `pagani-gpu-dcvs-min=342`, using stock DT points up to the existing ACD-off 734 MHz cap. Emergency limiting at 105°C and sensor-loss fallback remain active.

`test_a830dcvs` passes 873 checks with ASan/UBSan, including the new profile 1 thermal path and original profile behavior; `scripts/test-metal-profile.py` passes. Local x86 cannot compile the ARM64 instructions in `test_start`; the native ARM64 workflow will run it. The complete local ARM64 kernel/prelink passes: 128819200 bytes, SHA-256 `e2bfaf0f18470a0fb90ee9aa5ed32477546705e201b629e31473677d71164d18`, saved under `/mnt/wsl/unixnu-build/artifacts/gpu-thermal-20261107/`. The combined Run 42 cloud build subsequently passed; see the build record below. No phone operation is performed.


<a id="usb-wifi-logs"></a>

## USB / Wi-Fi 日志补充（2026-11-07，已纳入 Run 42）

Run 41 的最新实机反馈为：插线后电脑完全没有枚举反应，Wi-Fi 地址为 N/A；熄屏全黑和唤醒恢复日志已确认正常。诊断开发阶段保留 GPU 342–734 MHz / 85°C 候选，只补 USB 和 Wi-Fi 的诊断，并暂停小组件处理和完整构建。用户随后恢复合并构建，以下变更已纳入 Run 42。

CPU 行下方增加三行，随显示探针区域下移，熄屏期间不绘制：

| 行 | 字段 |
| --- | --- |
| `WIFI s… e… fw… net… mac… irq…` | `s` 为最后完成或失败的步骤；负数是失败步骤，`e` 为初始化或协议栈错误。101–104 为硬件调查，201–208 为供电，301–307 为 PCIe，401–406 为端点/DMA，501–506 为独立固件加载，601/602/603 为协议栈启动/启动返回/网络服务发布。`fw` 是协议栈内部阶段，`net=1` 为网络服务发布。`mac` 是位掩码：1=从 unique-chip-id 推导，2=`/chosen` 属性存在，4=`arm-io/wlan` 属性存在；7 表示这三项完成，不代表已经联网。`irq` 为 MSI 次数。 |
| `WIFI s… e… pm… p… a…` | 后续候选在 PMIC 读取失败时使用此行：`pm` 是底层错误，`p` 是十六进制 PPID，`a` 是 APID（查找失败时为负数）。-19=无通道，-13=拒绝，-11=丢弃，-5=失败，-110=超时，-95=布局不支持，-14=MMIO 映射失败。 |
| `USB s… d… irq… c… ds… fs…` | 1=线程启动，2=映射，3=供电，4=时钟，5=PMIC repeater，6=PHY，7=core reset，8=DMA，9=硬件准备完成，10=加载 AppleUSBXDCI，11=发布控制器，12=已发布/等待接线，13=检测到接线，14=请求电源状态。负数为失败；`d` 是十六进制详情，`c=-1/0/1` 为未知或读取失败/未接线/接线，`ds` 为 DSTS，`fs` 为 SMMU fault。检测到接线不能证明 USB 枚举成功。 |
| `LOG …` | `RAM only; UFS off` 仅存内存；`waiting` 等待根布局或硬件操作释放；`UFS saved rounds=N err=M` 表示已完成 N 轮保存、累计 M 次写入错误；`UFS held` 暂停写入；拒绝/停止原因也会显示。 |

USB 同时把阶段和变化后的 DSTS/DCTL/event count/SMMU fault、IRQ、PMIC cable、复位/电源结果送入 `[usb]` 日志和内核消息缓冲；每秒至多一次状态快照。Wi-Fi 在每个完成的步骤更新行，运行时每秒刷新；详细 `[wifi]` 记录和现有 QMI 调试限流保持。截图包含三行即可先判断停在哪一层；完整日志供后续分析具体寄存器和固件交互。

### 分区保存

Run 42 至第五份 I/O 镜像使用 `pagani-ramoops=1 pagani-wifi-log=7 pagani-gpu-trace=0`，只存内存。2026-11-08 用户明确要求落盘后，当前 Metal profile 加入 `sheng-log=1 pagani-ufslog-ms=3000`，已重新生成独立启动镜像。当前运行中的第五份镜像无法追溯保存旧日志，须重新启动落盘镜像后采集。

复用 NativeUfs 的日志区：`unixnu` 分区末尾 32 MiB，绝对 4096 字节 LBA `61697792..61705983`，相对块 `16769024..16777215`。普通根卷和 DataStore 写入保持关闭。已有写入通道还包含其下方 256 MiB 的 export 区；本次不启用 Wi-Fi RDDM/其他大块导出，不能把底层接口描述成只有 32 MiB 写权限。

写入前检查布局、GPT 和区域首尾内容，连续三轮写入失败或 GPT 变化会关闭日志窗口。现有内容门禁只读区域首尾，不能据此证明整个预留区为空；首次启用前应在 recovery 核对预留区用途和内容。USB 初始化与电源请求使用独立的 quiet bit 7：先给步骤记录落盘时间，再暂停 writer，正常退出和失败都释放该位；Wi-Fi 保留 bit 3。暂停沿用现有 writer 的 drain 等待机制，不能保证突然掉电无风险。该设备记录的 `bDataReliability=0`，异常掉电期间的 UFS 写入风险仍然存在。

### 回到 recovery 后只读提取

需要 recovery 的 root ADB，电脑上有 Python 3.11+ 和 adb。在设备仓库目录运行，序列号使用 `adb devices` 列出的值：

```sh
python3 scripts/read-recovery-ufslog.py --serial SERIAL --output ufslog-window.bin
python3 ../UniXNU-OnePlus13T-reference/tools/gpu-test-loop/read-ufslog.py --from-file ufslog-window.bin --no-export --runs out/ufslog
```

Windows 可用 `py -3` 替换 `python3`，或通过 `--adb C:/path/to/adb.exe` 指定 adb。脚本用二进制管道读取，不依赖 PowerShell 的重定向编码；不会执行 `su`、手机端 `dd of=`、挂载、格式化或写分区。

提取前要求 root、`/dev/block/by-name/unixnu` 的真实起点/容量与 `board.toml` 一致；固定核对完整 32 MiB 长度，拒绝覆盖已有输出。解码复用现有 CRC 校验与多快照合并工具。保留原始 `ufslog-window.bin` 和 `out/ufslog` 下本次解码目录；若内容全空，通常表示尚未启用保存；无法识别的内容应保留检查，不要清零。日志可能含设备和网络标识，分享前检查。

### 本地验证

新增状态行的实际渲染器、睡眠/唤醒、截断、边界和 panic 所有权检查通过；UfsLog writer、USB 硬件/quiet 位模型、Wi-Fi bring-up 的 17,739 项断言，以及 NativeUfs 的读写范围/日志端到端测试通过 ASan/UBSan。recovery 工具的 root、错误几何、短读、二进制保真及禁止覆盖检查通过。BootProgress、PaganiUsb 和 PaganiWifi 已通过实际 ARM64 组件编译；USB 的 21H461 ABI 检查通过。后续完整内核与云端构建已通过，见下文；手机验证尚未执行。这些变更提供诊断信息，未证明修复 Wi-Fi 或 USB。


## GPU / Wi-Fi / USB 合并构建（2026-11-07）

用户已要求构建包含 GPU 调频与 Wi-Fi/USB 诊断的新内核。本轮重新生成 Metal profile，将前述全部改动纳入同一份源码输入，先跑 D 盘隔离工具链的完整内核，再运行全新的 GitHub Actions 构建和配套用户态/Data/trust 制作，不复用 Run 41 内核。日志参数保留 `pagani-ramoops=1 pagani-wifi-log=7 pagani-gpu-trace=0`，`sheng-log=1` 仍未启用。

本地完整 ARM64 编译、最终链接和预链接通过。新内核为 128,819,200 字节，SHA-256 `a779853ec7f0a4be73069611131989dacc00ff2204582b463955c7c8fd89ad03`，保存在 `/mnt/wsl/unixnu-build/artifacts/gpu-wifi-usb-20261107/`。检查确认实际产物包含 WIFI/USB/LOG 文本，`boot_progress_io_row`、`pagani_wifi_start`、`pagani_usb_start`、`ufs_log_start` 位于可执行段并具备实际实现。本地预检沿用与已验证 Run 36 Data 镜像匹配的 UUID；云端重新生成配套 Data，不能混用两套输入。

用户明确批准推送和 Actions 后，设备仓库提交 `9528af9` 与 v26 源码包已发布。源码包为 1,004,720 字节，SHA-256 `92271324f856786ef804330c93b524a2f34c937889f7353e0930516c847ee002`。[Run 42](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42383781767) 已全部成功，移植记录 CI `42383768533` 通过。全新内核编译/链接/预链接、49 项 A830 检查（0 失败、0 跳过）、导入的 XNU 回归、Metal/Turnip/Wi-Fi 构建、签名 Data/trust 及 Metal 接口/编译器/堆复用/扫描输出回归全部通过。下载产物为 `oneplus13t-metal-42`（artifact `13580991125`），保存在 D 盘 `artifacts/actions-run42`，工作区入口为 `out/oneplus13t/actions/metal-main-42/`。

| 产物 | 字节数 | SHA-256 |
| --- | ---: | --- |
| `kernel/kernel.macho` | 129638400 | `2d3e9494517870954a8b4e05384cfcc3528bbf2e2bdb4be064a5b277b564815e` |
| `metal/data.dbrdisk` | 38790624 | `66d53c55d66cd4c59f18fd4ca37740bd9aabab45b176cb7d8a743375a785cc6b` |
| `metal/owner-trust.bundle` | 61504 | `415b14f909368dcfe7d7f2a3db7f4af5e1ed9015c226f0aa005d62a00bc61563` |
| `out/oneplus13t/boot/metal-main-42/boot.img` | 102273024 | `073a16ce49ababa5b638f49dee09f5018eab1e9a4427c426af316880fd254ec0` |

配对 Data UUID 为 `E88AC71F-AF0E-485A-9077-4F7D81E3DC45`，完整 1 GiB 逻辑内容的 SHA-256 为 `e1284d812b03e842ad0f0dc7c38074b1d7224f70bbf464a616c78eca0d12fb13`。实际内核与云端哈希一致，新增诊断入口位于可执行段；Data 的逻辑内容、固件 pin、561 个原始 launchd job、owner CDHash 与原始 Apple trust 模块均已核对。

使用现有 `package-integrated.py 42` 打包，保留 Run 36 已测 UEFI 和原机 DTB；176 MiB FAT、配套 kernel/Data/trust、实际 ADT wlan 节点和全部 GPU/Wi-Fi/USB/日志参数、Android v4 完整封装回读通过，Android ramdisk 为零。打包日志保存在 `out/oneplus13t/boot/metal-main-42/packaging.log`。UFS 持久日志参数仍未启用。本轮未操作手机；GPU 性能/温控、Wi-Fi 连接、USB 枚举待实机验证，小组件与冷启动问题没有新增修复结论。


### Run 42 临时启动（2026-11-08）

用户确认 Fastboot 已连接并要求测试。启动前重新核对 `boot.img` 的 102,273,024 字节大小和 SHA-256 `073a16ce49ababa5b638f49dee09f5018eab1e9a4427c426af316880fd254ec0`，目标为 `3B15BB01BAT00000`、产品 `sun`、`is-userspace=no`。北京时间 01:02:43 使用指定 Windows platform-tools 执行 `fastboot -s 3B15BB01BAT00000 boot <Run 42 boot.img>`；Sending 返回 OKAY（2.300 秒），Booting 返回 OKAY（0.337 秒），总耗时 3.043 秒，退出码 0。未刷写分区。日志为 `out/oneplus13t/boot/metal-main-42/fastboot-boot-20261108-010243.log`。

01:03:14 的只读主机检查确认设备已离开 Fastboot，Windows 未发现匹配的 Apple/手机 USB 设备或 USB 错误。用户随后确认 Run 42 已进入桌面。01:18:00 再次只读检查 Windows，仍未发现匹配的 Apple/手机 USB 设备或 USB 错误。系统启动已通过本次人工观察；GPU 频率/温度、流畅度和 WIFI/USB/LOG 三行数值尚未取得，不能据此确认调频效果或 Wi-Fi/USB 可用性。


## Run 42 的 USB / Wi-Fi 停点与修复候选（2026-11-08）

用户确认运行更流畅，但 App Library 和应用冷启动仍有长帧，小组件仍不可见。截图显示 GPU 734 MHz、71°C，SLOW 约 555 ms、gap 约 557 ms、copy 约 9.7 ms。用户要求先处理 Wi-Fi 和 USB；GPU/小组件的进一步分析延后。截图没有进程崩溃记录，不能据此确认组件反复崩溃。

本次截图的 Wi-Fi 为 `s-202 e-3 fw0 net0 mac3 irq0`，USB 为 `s-7 d0 irq0 c-1 ds0 fs0`，LOG 为 RAM only / UFS off。Wi-Fi 停在 S7I 读取失败、尚未投票七路电源和加载固件；USB 已越过电源、时钟、repeater、PHY 与控制器复位，停在 DMA 准备，尚未发布 AppleUSBXDCI。

USB 规划器错误要求 OAS 至少 40 位，而此前本机只读采集为 `IDR0=0x4c017e84 IDR1=0x60000053 IDR2=0x5111`，IAS/OAS/UBS 均为 36 位。这些实际值让旧实现的主机回归失败；候选接受 36 位，TCR2.PASize 与页表物理地址上限同步改为 36 位，保留 2–64 GiB identity table、stream 冲突、context bank 占用和映射边界检查。修复后的 ASan/UBSan 模型通过。`s-7` 的 detail 分别为 map 1、锁 2、规划 3、分配 4、prepare 5、物理地址 6、TLB 超时 7、读回 8。

Wi-Fi 的 `0x8ad` 与原机 `regulator-ocp-notifier/periph-8ad-supply` 对应的 S7I 一致；SPMI 主总线与 observer 布局也与原机 DT 和同版 Linux 驱动一致。现有信息不足以确认失败来自 APID 缺失、权限、超时还是版本检查。候选保留 PMIC 返回码，屏幕失败行显示 `pm` 错误、`p` PPID、`a` APID；RAM/IOLog 保留 owner、原始 status、arbiter version/count。读取错误与 RPMh 投票错误分开保存。拒绝/丢弃/失败/超时和 S7I 失败后零投票回归通过：PMIC 1,313 项、bring-up 17,741 项检查。没有启用跳过 S7I 检查的参数。

### 本地测试镜像

D 盘隔离工具链执行完整 `./unixnu kernel -j 6`，ARM64 组件编译、USB 21H461 ABI 检查、最终链接和预链接通过。日志为 `/mnt/wsl/unixnu-build/artifacts/logs/usb36-wifi-pmic-20261108.log`；实际内核包含新的 PMIC 错误格式和强 Wi-Fi/USB/诊断入口，配对 UUID 为 Run 42 的 `E88AC71F-AF0E-485A-9077-4F7D81E3DC45`。这是本地 Linux 构建，不是新的 Actions 结果。用户态未变，沿用 Run 42 已验证的 Metal/Wi-Fi Data 与 trust，完整逻辑 Data、固件 pin、561 个原始 launchd job、CDHash 和原版 Apple trust 再次核对通过。

- 内核：`out/oneplus13t/actions/metal-main-local-io-20261108/kernel/kernel.macho`，128,819,200 字节，SHA-256 `dea263b48d027778d5946ad02ef2944b1e4fb4b3743d843b48a206f2ddcebecd`。
- 启动镜像：`out/oneplus13t/boot/metal-main-local-io-20261108/boot.img`，102,178,816 字节，SHA-256 `64d131c39681d36ecb6dc63bccdde19ecc43456216f728d63641402283f06ab5`。
- 源码输入：`.ci-inputs/oneplus13t-integrated-sources-20261108-v27.tar.gz`，393,541 字节，SHA-256 `5db5f85b9636f95b2e5aa384442751393c6413e45b3786f7edfdfdebe674a575`；七个源码仓库，不含固件或运行时 DTB。

保持原 Run 42 的 GPU/Wi-Fi/USB 参数、已测 UEFI 和原机 DTB。实际 FAT 中的 kernel/Data/trust、wlan ADT、启动参数及完整 Android v4 镜像读回通过，打包日志为镜像旁的 `packaging.log`。UFS 持久日志仍关闭。本轮没有重启或刷写手机；USB 枚举及 Wi-Fi 根因仍需下一次临时启动的 `USB` 和 `WIFI pm/p/a` 行确认。

### 本地候选临时启动

用户确认回到 Fastboot 并要求继续测试。2026-11-08 01:47:29 +08:00，再次核对新镜像大小/SHA-256、设备 `3B15BB01BAT00000`、产品 `sun` 和 `is-userspace=no`，执行临时 `fastboot boot`。Sending 返回 OKAY（2.332 秒），Booting 返回 OKAY（0.337 秒），总耗时 3.040 秒，退出码 0，未刷写分区。日志为 `out/oneplus13t/boot/metal-main-local-io-20261108/fastboot-boot-20261108-014729.log`。

01:47:54 只读检查确认手机离开 Fastboot，Windows 未发现匹配的 Apple/手机 USB 设备或 USB 错误。系统界面、USB 新阶段和 Wi-Fi 的 `pm/p/a` 值等待用户观察；bootloader 接受镜像不代表 USB/Wi-Fi 已恢复。


### local-io 实机结果与第二轮候选

用户读回 `WIFI s-306 e-11 fw0 net0 mac3 irq0`、`USB s-7 d3 irq0 c-1 ds0 fs0`。Wi-Fi 本次已越过 S7I 读取与电源阶段，停在 PCIe 一秒内未进入 L0；不能由一次通过认定此前的 PMIC 读取问题稳定消失。USB 仍在 SMMU 规划阶段失败，尚未写入该映射或发布 AppleUSBXDCI。

对照 PaganiBt、原机时钟资料和 [Linux SM8750 时钟表](https://github.com/torvalds/linux/blob/master/drivers/clk/qcom/clk-rpmh.c)，Wi-Fi 上电路径缺少 RF_CLK1 的 `rfclka1 +4 = 1` 请求。第二轮候选在 WLAN_EN 前通过现有 RPMh VRM 接口请求时钟，失败返回 `-202/-16`，保留 S7I 保护。PCIe 超时行改为显示 `d` PORT_DEBUG0/1、`ph` PCS status、`sl` sleep-clock result、`rf` RF_CLK1 request result，均使用已采集状态。

USB 保留规划器的全部拒绝条件，新增 `p/r/v/x`：原因、寄存器偏移、值和关联值。原因 1 为 stage/granule，2 为布局，3 为地址宽度，4 为无效 bank 引用，5 为 masked SID 重叠，6 为重复 SID，7 为无空闲 stream slot，8 为无空闲 bank。失败后不写 SMMU；不会为了越过 `d3` 接管冲突映射。八类拒绝条件及实际 36 位 ID 模型通过 ASan/UBSan；Wi-Fi bring-up 17,868 项及 quiet 检查通过。完整新内核与启动镜像已完成，实机功能仍待确认。


第二轮完整构建由 D 盘隔离工具链执行 `./unixnu kernel -j 6`，Wi-Fi/USB 组件、USB 21H461 ABI、最终链接和预链接通过，日志 `/mnt/wsl/unixnu-build/artifacts/logs/wifi-refclk-usb-plan-20261108.log`。本地构建没有触发新的 macOS Actions。

- 内核：`out/oneplus13t/actions/metal-main-local-io2-20261108/kernel/kernel.macho`，128,819,200 字节，SHA-256 `07306d7b37105421f94fff5506a4b76f4ebdc3dac0357a7e57d420fad1a95aed`。
- 镜像：`out/oneplus13t/boot/metal-main-local-io2-20261108/boot.img`，102,178,816 字节，SHA-256 `5ffbbc7acf3a6ad56477a22e0e9546e64feb08e01ab350e676fd5a8ca3938e87`。
- 源码包：`.ci-inputs/oneplus13t-integrated-sources-20261108-v28.tar.gz`，428,125 字节，SHA-256 `f5336cff429ed0d7a8004aa5cef4381f362f87d12299645ccf83d617028f3b8b`。

实际内核含 RF_CLK1 请求和新的 WIFI/USB 格式；配对 Run 42 UUID `E88AC71F-AF0E-485A-9077-4F7D81E3DC45`。完整 Data、固件 pin、561 个原始 launchd job、owner CDHash、原版 Apple trust，以及 FAT 文件、wlan ADT、启动参数和 Android v4 封装读回通过。保留原 GPU 参数、已测 UEFI/DTB、UFS 持久日志关闭。旧 local-io 镜像保留。第二轮候选尚未临时启动，Wi-Fi 连接和 USB 枚举仍未恢复验证。


### 第二轮候选临时启动

用户确认 Fastboot 已连接并要求继续测试。2026-11-08 02:11:06 +08:00，核对第二轮镜像大小/SHA-256、设备 `3B15BB01BAT00000`、产品 `sun` 和 `is-userspace=no` 后，执行临时 `fastboot boot`。Sending 返回 OKAY（2.329 秒），Booting 返回 OKAY（0.337 秒），总耗时 3.123 秒，退出码 0，未刷写分区。日志为 `out/oneplus13t/boot/metal-main-local-io2-20261108/fastboot-boot-20261108-021106.log`。

02:11:23 首次只读检查仍看到 Android Bootloader Interface，fastboot 序列号暂显示问号。02:12:03 再次检查确认该接口消失，fastboot 无设备，Windows 未发现匹配的 Apple/手机 USB 设备或 USB 错误。尚未收到新镜像的界面状态和完整 WIFI/USB 行；无法据此认定 PCIe 或 SMMU 停点已越过。未执行再次启动或重启。


### 第二轮实机停点与第三轮候选

用户读回 `WIFI s602 e0 fw2 net0 mac3 irq52`、`USB s-7 d3 p6 r814 v80000040 x5`，静置及插拔 USB 后 Wi-Fi 数值仍不变。Wi-Fi 已越过 PCIe 和栈启动调用，但 `fw2` 仅由 PCI probe 返回设置，不能据此确认固件就绪；接口尚未发布。USB `p6` 明确来自第二个精确匹配 SID `0x40` 的 SMR：offset `0x814`、value `0x80000040`，对应 S2CR `0x5`。

第三轮候选在 USB 控制器停止、持有 AppsSmmuLock、页表准备成功后，清除并读回全部精确 USB SID 项，再向未占用 bank 建立唯一映射。带掩码的重叠继续拒绝，旧 bank 和非 USB stream 保留；无效计划不写寄存器，清除被拒绝时返回 DMA detail 9。保留 128 个可靠匹配项的范围，额外 Qualcomm 项的固件访问差异参见 [Linux qcom_smmu_cfg_probe](https://github.com/torvalds/linux/blob/master/drivers/iommu/arm/arm-smmu/arm-smmu-qcom.c)。重复项回归在旧实现上失败，修正后通过；ASan/UBSan 还检查共享旧 bank、UFS、其他 SID、额外项不变以及清除失败路径。

Wi-Fi 在等待栈就绪时显示已有日志环的最后一条：`WIFI f… e… i…` 加相对时间、日志级别和文本前缀，网络 ready 后恢复常规行。真实格式函数的环绕、长度、PMIC/PCIe 错误优先级和 ready 切换测试通过。暂不依据 `fw2` 猜测并修改固件流程。第三轮完整内核和镜像已构建，未操作手机。


第三轮完整本地 `./unixnu kernel -j 6`、USB 21H461 ABI 检查、最终链接与预链接通过；日志 `/mnt/wsl/unixnu-build/artifacts/logs/usb-duplicate-wifi-stack-20261108.log`。

- 内核：`out/oneplus13t/actions/metal-main-local-io3-20261108/kernel/kernel.macho`，128,819,200 字节，SHA-256 `7878b58be93425a9367ddda07813a30820dbc5c5804a974fb30ac44ca8ada913`。
- 镜像：`out/oneplus13t/boot/metal-main-local-io3-20261108/boot.img`，102,178,816 字节，SHA-256 `d54883bbd466165ca27381622c51039472faf50bde4236e6435bea6a398de37d`。
- 源码包：`.ci-inputs/oneplus13t-integrated-sources-20261108-v29.tar.gz`，431,518 字节，SHA-256 `4deeaba3ca9a52c8ad4ec0c93986ee586347a8e7029cc26ca381cbeb41e982ab`。

实际内核中已检查 USB detach 和 Wi-Fi 日志格式及强入口；与 Run 42 的 UUID `E88AC71F-AF0E-485A-9077-4F7D81E3DC45`、Data/trust 配对。完整 Data、固件 pin、561 个原始 launchd job、owner/Apple trust、FAT、wlan ADT、启动参数和 Android v4 封装读回通过。保持 GPU 参数、已测 UEFI/DTB，UFS 持久日志关闭。没有运行新的云端内核构建，也没有临时启动第三轮镜像；USB 枚举和 Wi-Fi 栈停点待下一次实机验证。


### 第三轮候选临时启动

用户确认 Fastboot 已连接并要求继续测试。北京时间 2026-11-08 02:26:54，核对镜像大小/SHA-256、设备 `3B15BB01BAT00000`、产品 `sun`、`is-userspace=no` 后，执行临时 `fastboot boot`。Sending 返回 OKAY（2.335 秒），Booting 返回 OKAY（0.336 秒），总耗时 3.036 秒，退出码 0，未刷写分区。日志为 `out/oneplus13t/boot/metal-main-local-io3-20261108/fastboot-boot-20261108-022654.log`。

02:27:12 的只读检查仍见 Android Bootloader Interface，fastboot 序列号显示问号；02:27:51 复查时接口已消失，fastboot 无设备，Windows 未发现匹配的 Apple/手机 USB 设备或 USB 错误。尚未收到系统界面、USB 新阶段及 Wi-Fi 栈日志；不能由 bootloader 接受镜像认定 SID 接管或网络恢复通过。未执行第二次启动或重启。


### 第三轮实机结果与 USB 接口修正

用户读回 `WIFI f2 e0 i52 11235 3 failed to start firmware: -5`、`USB s13 d8 irq0 c1 dsd23e74(变化) fs400`。USB 已越过 DMA 和控制器发布并检测到线缆；`d8` 是 `kIOPMNotYetInitialized`，来自当前直接调用的电源请求。SMMU FSR `0x400` 只表示翻译格式，没有故障标志。

核对 21H461 原版二进制，slot 227 实为传输函数 `ioGated`，此前误命名为 desiredPower 并覆盖；原版也没有 `standardMuxOnly` 配置。第四轮候选保留 slot 227，使用原版经过 command gate 的 cableConnect/cableDisconnect（204/205），记录 goOnBus（177）的返回值，选用原版 `standardBringup` 中的 AppleUSBMux 配置。构建时校验槽位、指令字节、on-bus 字段和配置 personality；偏移槽位的负例被拒绝。新 USB 行为 `s/d/irq/on/dc/ev/f`，分别包含阶段、总线请求返回值、中断、实际 on-bus、DCTL、事件计数、排除格式位后的 SMMU 故障。

Wi-Fi 的错误位于 firmware-ready 通知后的 QMI 启动配置，最后一条汇总覆盖了具体失败请求。候选在等待时逆序轮显最近 12 条已有日志，每条分 a/b/c 三页、每页最多 44 字符、每三秒切换；屏幕移除时间/级别前缀，RAM 日志不变。实际格式函数通过完整尾段、前一条错误、环绕和错误优先级的 ASan/UBSan 检查。未改动固件请求流程。USB 主机回归、精确 ABI 检查及完整内核构建通过。手机继续运行第三轮镜像，USB 枚举和 Wi-Fi 网络恢复尚未验证。


第四轮完整本地 `./unixnu kernel -j 6`、最终链接与预链接通过，日志 `/mnt/wsl/unixnu-build/artifacts/logs/usb-cable-wifi-qmi-20261108.log`。实际 ARM64 ABI 审计确认 177 为原版 goOnBus 绑定，204/205 为正确线缆方法，227 继承原版传输函数。实际内核含 standardBringup 和新诊断格式，旧 standardMuxOnly 和误命名 desiredPower 符号已移除。

- 内核：`out/oneplus13t/actions/metal-main-local-io4-20261108/kernel/kernel.macho`，128,819,200 字节，SHA-256 `f26f1e778ad86b715fad30d1ff3f787e58faef7fe6c50cc96b6674d0c887801f`。
- 镜像：`out/oneplus13t/boot/metal-main-local-io4-20261108/boot.img`，102,178,816 字节，SHA-256 `2573a5c1787eaf0c4ce7cd79409078ec1a442ed4abe62433d6b5fdc3e9ac92f2`。
- 源码包：`.ci-inputs/oneplus13t-integrated-sources-20261108-v30.tar.gz`，432,831 字节，SHA-256 `daff1676cc7be8198b0fd9d50e7ab0629dee7e1fa52daa0fce59aafc289dc3ab`。

配对 Run 42 UUID `E88AC71F-AF0E-485A-9077-4F7D81E3DC45` 和未变 Data/trust。完整逻辑 Data、固件 pin、561 个原始 launchd job、owner/Apple trust、FAT 内容、wlan ADT、启动参数和 Android v4 读回通过。保留 GPU 参数及已测 UEFI/DTB，UFS 持久日志关闭。构建后 VHDX 为 35,303,456,768 字节，低于 80 GB。没有运行新的云端内核构建或操作手机；USB 枚举和 Wi-Fi 网络仍待实机。


### 第四轮候选临时启动

用户确认 Fastboot 已连接并要求继续测试。北京时间 2026-11-08 02:48:36，核对第四轮镜像大小/SHA-256、设备 `3B15BB01BAT00000`、产品 `sun`、`is-userspace=no` 后，执行临时 `fastboot boot`。Sending 返回 OKAY（2.275 秒），Booting 返回 OKAY（0.336 秒），总耗时 2.943 秒，退出码 0，未刷写分区。日志为 `out/oneplus13t/boot/metal-main-local-io4-20261108/fastboot-boot-20261108-024836.log`。系统界面、USB 新行和 Wi-Fi 启动请求错误待用户观察。

02:48:54 首次只读检查仍见 Android Bootloader Interface，fastboot 序列号暂显示问号；02:49:21 复查时该接口已消失，fastboot 无设备，Windows 未发现匹配的 Apple/手机 USB 设备或 USB 错误。等待新的 USB `s/d/irq/on/dc/ev/f` 和 WIFI `L…a/b/c` 错误日志，未执行第二次启动或重启。

### 第四轮 USB 枚举与社区对照

用户随后报告 `USB s13 d0 irq1176 on1 dc80600000 ev0 f0`。北京时间 2026-11-08 02:59 的 Windows 只读检查识别到 `VID_05AC&PID_12AB`，设备名称为 Apple Mobile Device USB Composite Device 和 Apple Mobile Device USB Device，状态均为 OK；03:04 复查结果相同。第四轮镜像已通过 USB 枚举。`ev0` 是当时事件计数快照，不能据此否定已完成的枚举。Windows 接口 ID 含 `RESTORE_MODE`；这不能证明手机进入了 recovery，也不能证明正常数据服务已就绪。本机未安装 Apple Mobile Device 服务，TCP 27015 没有 USBMux 监听，尚未验证配对、lockdown 或数据传输。

Wi-Fi 读数为 `WIFI f2 L03a qmi failed to set mode request`，完整模式编号和错误码尚缺。`L01` 到 `L12` 逆序轮播已有日志，每条 a/b/c 各三秒；短日志后续页面为空属于正常显示。数字变化本身不代表新增故障。需要完整同编号的 a/b/c 才能区分 mode 7 校准、mode 4 关闭和 mode 0 正常启动，以及发送、等待或固件拒绝。

按用户要求更新相关社区仓库引用并核对实现：

- [QcomDwc3 e4efe95](https://github.com/UniXNU/QcomDwc3/tree/e4efe95c903a737e0f5955e5b50a8fb4d2a7d718) 已记录 SM8550／iPadOS 27 的 USB 2/3 枚举、信任、配对和 lockdown。其独立 SID 0x40 一致性映射及原版 USB 栈接入方式已用于本地设计；本地继续使用 21H461 线缆 ABI、SM8750 M31 PHY 和原版存在的 standardBringup 配置。社区的 USB 3、host 或其他系统 ABI 不能直接作为本机验证结果。
- [Ath12kWifi 4377166](https://github.com/UniXNU/Ath12kWifi/commit/437716609021d0b9df1cfc1a067ca2bf801ceafd) 保留 MHI 固件缓冲区供运行时分页，[26058d8](https://github.com/UniXNU/Ath12kWifi/commit/26058d877b00cbafe9ce0cbe8ecdc743702a129b) 补上按需内存的 QMI 能力回应；当前源码和实际构建输入已包含这些修复及后续更新。
- [sheng 的实机记录](https://github.com/UniXNU/UniXNU-sheng/commit/08cde20edc3254ed6f7df8d0f5384fb887786e8f) 有 WCN7850 扫描、WPA2、DHCP 和流量证据。本机为 Peach/WCN7880 家族，另有冷启动校准与重启流程；已对照其校准 hooks，当前局部日志不足以判断失败的是哪次模式切换。OnePlus 13T 参考仓库仍把网络列为 planned，DroidVM 的网络依赖虚拟设备，均未提供可直接套用的本机 Wi-Fi 成功证据。

本次只更新观察与比较记录，没有改动运行代码、重建镜像或再次操作手机。下一步读取具体 QMI 请求错误，再选择针对性修正；GPU/小组件继续延后。


### Peach 校准阶段崩溃与第五轮诊断候选

用户补充的日志按发生顺序为：AUX_UC 请求返回 result 1 / error 90，校准报告成功，随后 `system error detected`、`ignore reset dev flags 0x12`，mode 7 请求以 `-110` 超时；继续尝试正常模式时，WLAN INI 发送返回 `-5`。因此最后的 `failed to start firmware: -5` 是崩溃后的下游错误。QMI error 90 是 `INCOMPATIBLE_STATE`，不能单凭它断言固件文件损坏或 AUX 是崩溃根因。

对照本机固件对应的 [OnePlusOSS cnss2](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/tree/6a196f79/vendor/qcom/opensource/wlan/platform/cnss2)，厂商同样在 M3 后发送 AUX，且根据目标能力决定是否发送；简单调换两步顺序没有证据。Peach Linux 分支仍是 bring-up，未找到已通过本机无线校准的社区修复。校准/微码策略保持原样，先取得固件自己的崩溃记录。

当前源码有两个诊断问题：`ath12k_debug_mask=0` 隐藏了 BOOT 类的 `MHI_CB_EE_RDDM` 通知，使依赖它的已有读取器未被调用；固件在 `QMI_FW_READY_COMPLETE` 前崩溃时，原版 reset 路径又直接返回。候选启用 BOOT 类，保留 HTT/WMI 等包调试关闭。读取结束后，屏幕从现有环形日志中优先轮显 `rddm` 断言和读取摘要，标为 `R01a/b/c` 等；若没有相关记录，继续显示原来的 `L` 日志。RAM 日志及校准流程不变。

实际状态行的环绕、早期断言优先级、完整分页、读取失败回退和错误优先级检查通过 ASan/UBSan；现有 RDDM 读取器 253 项边界检查及 quiet 检查通过。导出到 recovery reader 的附加检查因本地缺少 `工具/gpu-test-loop` 未执行，本次没有修改导出路径。首次完整构建发现状态行使用了内核 shim 未声明的 `strstr`；改为复用已有 `has`，清理构建缓存后重建通过。实际 ARM64 启动对象确认通过 `ath12k_debug_mask` 写入 BOOT 掩码 `0x20`。手机继续运行已通过 USB 枚举的第四份镜像，未重启或刷写。


第五份镜像 `out/oneplus13t/boot/metal-main-local-io5-20261108/boot.img` 已完成：102,178,816 字节，SHA-256 `f7aaf61f334403e76ce7c23d6cdd1b2734138561940d50ac8bf48cf4f20341f2`。新内核 128,819,200 字节，SHA-256 `d8f8549efa9d11532b8ab5e3910f8077df52dfddbd6f6e935e9941efee8436b7`。源输入为 `.ci-inputs/oneplus13t-integrated-sources-20261108-v31.tar.gz`（432,386 字节，SHA-256 `6ef21eddfad5724ebc902af79f792ac435cd618d946c6a77175cfd8066e0d90a`）。

Linux 完整内核/预链接、诊断入口和字符串、Run 42 Data UUID/内容、签名信任缓存与原有 Apple 模块、Wi-Fi 固件清单和 561 个 launchd 原条目均通过核验。FAT 文件、ADT 参数和完整 Android v4 容器读回通过，记录在镜像旁的 `packaging.log`。复用已验证 UEFI/DTB、Run 42 Data/trust 与现有 GPU 参数，UFS 写入仍关闭。D 盘 VHDX 为 35,672,555,520 字节，未达到 80 GB 清理阈值。本轮没有新增云端内核构建；Wi-Fi 修复需后续固件断言与联网实测。

用户确认回到 Fastboot 后，再次核对镜像 SHA-256、设备序列号和 `sun` / `is-userspace: no`。2026-11-08 03:18:29（Asia/Shanghai）执行第五份镜像的临时 `fastboot boot`，Sending `OKAY` 2.336 秒、Booting `OKAY` 0.337 秒，总计 3.076 秒，退出码 0。未刷写分区；日志位于镜像旁的 `fastboot-boot-20261108-031829.log`。桌面状态及新增 `WIFI R` 崩溃记录等待观察。

03:19:08 首次检查时 Fastboot 已消失，Windows 尚无匹配 USB 设备。03:19:48 复查出现 `05AC:12AB`，Apple Mobile Device USB Composite Device 和 USB Device 均为 OK，确认第五份镜像仍可完成 USB 枚举。配对与数据服务未测试。


### 第五份内核的 UFS 日志镜像（2026-11-08）

用户表示屏幕轮显难以抄录，明确要求把日志写入存储，并确认第三方 recovery 与 Android root ADB 均可用。本轮只在 Metal profile 启用现有 UFS writer，每 3 秒保存；不改内核、校准流程或日志格式。`pagani-wifi-log=7` 保持完整固件二进制导出关闭，保存内核消息及 ramoops 中的 Wi-Fi/USB/RDDM 文本。底层日志接口仍包含其下方 256 MiB export 区，本次参数不请求写入该区。

镜像为 `out/oneplus13t/boot/metal-main-local-io5-ufslog-20261108/boot.img`，102,178,816 字节，SHA-256 `5db6d78cff20fad41de257e76311367c6bcb63ab49bfa00ec405338c595b6cdd`。沿用第五份内核 `d8f8549e…`、v31 源输入、Run 42 Data/trust 和已验证 UEFI/DTB。实际 FAT/ADT 参数与完整 Android v4 容器读回通过。profile 隔离检查、recovery root/几何/短读/二进制/拒绝覆盖检查和现有 UFS writer ASan/UBSan 均通过；其真实输出样本由现有 reader 解码出 1,129 条 CRC 验证记录。

首次启用顺序：先进入 root recovery，用上方读取命令备份完整 32 MiB 到新的 `ufslog-before.bin` 并核对内容。确认预留区后，以 `adb reboot bootloader` 回到 Fastboot，再临时启动本镜像。进入系统后等待至少 30 秒，并确认 `LOG UFS saved rounds=N err=0` 的 N 增长；`waiting`、`held` 或 `refused` 不能作为保存成功证据。

采集后优先使用系统关机界面，待关机完成再进入 recovery。关机后电源键加音量减是[一加官方手册](https://service.oneplus.com/content/dam/support/user-manuals/common/OnePlus_11_5G_User_Manual_EN.pdf)列出的 recovery 组合；若已在 Android，用 `adb reboot recovery`，若已在 Fastboot，用 `fastboot reboot recovery`。进入 recovery 后重新列出 ADB 序列号，再按上方命令读到新的 `ufslog-window.bin` 并离线解码。不要在导出前再次启动启用日志的 UniXNU 镜像，因为新一轮会重写日志头。Fastboot 本身不提供这份脚本使用的 root shell/分区片段读取，实际提取通过 recovery ADB 完成。

落盘镜像已在下述预检后临时启动，实际日志保存/导出仍待执行。持久写入受现有范围门禁与电源键暂停保护，但异常掉电期间的 UFS 风险仍存在。


用户确认进入 recovery 后，实际识别 PKX110 / `3.7.1_16-OnePlus_13_T`，`id -u` 为 0，目标节点为 `/dev/block/sda16`。原 reader 在 Windows `adb.exe` 下把多余的 `sh -c` 引号带入远端，`id -u` 被当作单个程序名，造成 root 误判。改为直接传给 `exec-out` 的命令字符串；实际身份、链接与二进制零字节读取恢复正常，原 root/几何/短读/禁止覆盖检查仍通过。

修正后的 reader 核对起点和容量与 `board.toml` 一致，完整读取 33,554,432 字节到 `out/oneplus13t/logs/ufslog-before-20261108.bin`，全区为零。随后按用户确认的流程执行 `adb reboot bootloader`，再次核对 `sun`、非 userspace 模式与落盘镜像哈希。2026-11-08 03:30:55（Asia/Shanghai）临时启动：Sending OKAY 2.334 秒、Booting OKAY 0.337 秒，总计 3.069 秒，退出码 0。未刷写分区镜像；本次启动会请求已授权日志预留区的周期写入。日志位于镜像旁 `fastboot-boot-20261108-033055.log`。等待运行约两分钟后回 recovery 读取实际日志，不再要求手工抄屏。


<a id="combined-io6"></a>
### USB 配对与 Peach 校准修正（2026-11-08）

落盘日志已从 TWRP 读回。`out/oneplus13t/logs/ufslog-after-20261108.bin` 为完整 32 MiB；解码目录为 `out/oneplus13t/logs/decoded/20261108-033821-io5-ufslog/`。日志头记录 89 轮、20 个有效槽、0 次写入错误，5,665 条记录通过 CRC，97 个序号因环形缓冲区覆盖等原因缺失。启动参数和本次运行相符；这是已完成的实机保存与恢复导出验证。原始日志和手机固件留在本地忽略目录。

Wi-Fi 在约 38.877 秒完成校准报告，39.037 秒进入 RDDM。有效故障文本为 `cmnos_assert_patched.c:604:0x8Asserted in:0x1a9046c:0x1a90c80, line#192`。扫描内存中的其他 assertion/AUX 字符串不能直接当作本次原因。USB 日志记录 AppleUSBMux 注册、480 Mbps 连接、配置 1 及接口激活；Windows 的 Apple Mobile Device Service、27015 USBMux 端口和爱思助手服务均已运行。此前“缺少电脑服务”的观察已过时。

本轮修正以下已确认问题：

- 实际 ADT 缺少 `board-id` 和 `security-domain`。Metal profile 补上 21H461/iPad7,1 的 `12` 和 `1`，保留 `chip-id=0x8011`。沿用上游 `native-union-statfs-fsid.patch`，使覆盖根卷的 SystemOS 与原系统文件报告同一文件系统标识，供 Trust 提示判断。`sheng-aks-sls=3` 只在已启用的临时 KeyStore 环境返回无密码状态；未启用、其他参数及 CPU 默认 profile 保持原值。
- `peach.py` 原先把 CALDB 分配容量报为已下载校准文件长度，但该路径没有恢复文件。现在报告 0，让固件执行冷启动校准；校准报告、mode 7 或完成等待失败后停止本次启动。原厂 CNSS2 的文件下载返回实际文件长度，再用于 CAL_REPORT；见 [官方校准流程](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/blob/6a196f79/vendor/qcom/opensource/wlan/platform/cnss2/main.c)。这修正上报语义，尚未证明消除实机断言。
- AUX 请求只在目标 `fw_caps` 的 `0x04` 位有效时发送，与 [官方 WLFW 定义](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/blob/6a196f79/vendor/qcom/opensource/wlan/platform/cnss_utils/wlan_firmware_service_v01.h)及 CNSS2 能力检查一致；缺失能力时不发送。日志打印目标能力和 AUX 决策。
- 日志反复出现 supplicant 的 Launch Constraint Violation。`phone-wifi-service-launch.patch` 仅允许 stage 6 中具有 `CS_VALID|CS_SIGNED`、实际 vnode 路径恰为 `/usr/libexec/unixnu-wpa_supplicant` 的服务跨过该类别限制。先前的 MAC exec、签名错误检查和后续签名/代码页验证继续执行；其他程序仍经过原检查。没有启用全局 `sheng-no-lc`。

`peach-sim.sh out/sim-io6` 的 WCN7850 加十种 Peach 情况通过 ASan/UBSan，包括 capability 为零/缺失、CAL_REPORT 拒绝和 mode 7 拒绝；实际 QMI 解码确认报告长度为零且失败时没有 mission 请求。`test-mobile-services.py` 检查真实补丁函数的路径/签名/模式边界、临时 KeyStore 门限和根卷 FSID 条件；`test-metal-profile.py` 检查身份字段、参数唯一性及 CPU profile 隔离，均通过。完整内核与容器检查也已通过。GPU 策略保持 342 至 734 MHz、85°C 常规控制和 105°C 紧急限制，日志继续写入既有 32 MiB 预留区。


第六份镜像已生成：`out/oneplus13t/boot/metal-main-local-io6-20261108/boot.img`，102,178,816 字节，SHA-256 `29da45b386ecbdcaeafaed835001178b0484d0f980ffa8bdd358f95b2db1491c`。完整 Linux ARM64 构建和预链接成功，新内核 SHA-256 为 `5a961e5e477d88450d77930cf57ad32a40100d250b2f06108da125f46cd5e455`；内核实际包含能力协商、失败停止和 AKS 参数，新 XNU 源含两个服务/FSID 补丁。构建日志在 `/mnt/wsl/unixnu-build/artifacts/logs/usb-wifi-io6-20261108.log`。

配对检查确认沿用 Run 42 的签名 Data/trust 和 UUID `E88AC71F-AF0E-485A-9077-4F7D81E3DC45`，561 个原始 launchd job 和原始 Apple trust 模块不变。最终 FAT 逐文件读回、ADT 中 `0x8011/12/1` 身份、所有启动参数及 Android v4 完整解包读回通过；`packaging.log` 位于镜像旁。原有 KeyStore lifecycle/selector 边界使用 Clang 的 ASan/UBSan 通过；宿主 GCC 因既有 Clang pragma 拒绝编译，未更改驱动以迁就该工具差异。`test-mobile-services.py` 已接入 Metal CI。源码包 v32 仅含七仓库源码差异及测试，无手机固件或原始日志。生成镜像时未操作手机；爱思识别、Trust、Wi-Fi 校准完成和联网仍待这份镜像的实测。

2026-11-08 04:02:19 Asia/Shanghai，用户确认 Fastboot 就绪并要求测试。再次核对镜像 SHA-256、序列号 `3B15BB01BAT00000`、`product=sun` 和 `is-userspace=no` 后，仅执行 `fastboot -s 3B15BB01BAT00000 boot <上述 boot.img>`。发送返回 `OKAY`（2.323 秒），启动返回 `OKAY`（0.338 秒），总计 3.027 秒，退出码 0；没有执行分区刷写。日志位于镜像目录的 `fastboot-boot-20261108-040219.log`。04:02:37 仍短暂显示 bootloader USB，04:02:57 已消失；这两次 USBMux 列表均为空，继续等待系统完成启动。

04:04:06，Windows 出现 `05AC:12AB` 的 Apple Mobile Device USB Composite Device 和 USB Device，均为 `OK`，USBMux `ListDevices` 返回本机，DeviceID 为 6。04:05:02 的新连接为 DeviceID 7，USBMux 对 `Connect` 到 62078 返回 0，但随后 `lockdownd QueryType` 在 5 秒内未返回完整响应。这里仅确认枚举、USBMux 发现和端口连接，未确认爱思设备信息、Trust 配对或 Wi-Fi 联网；手机界面及本轮落盘日志待反馈/导出。两份只读探针日志为镜像目录下 `usb-windows-check.log` 和 `lockdown-readonly-check.log`。

用户随后确认：屏幕日志正常更新，但第六版停在苹果 logo，尚未进入桌面。USB 枚举/USBMux 发现不代表完整系统启动通过；当前将此版本记录为启动回归，后续日志与修正见下节。


<a id="combined-io7"></a>
### 第七版：启动回归与 I/O 故障边界（2026-11-08）

第六版日志已从 Android root ADB 只读导出到 `out/oneplus13t/logs/ufslog-io6-20261108.bin`；解码目录为 `out/oneplus13t/logs/decoded/20261108-041127-io6-apple-logo/`。148 轮写入、18 个槽、0 次写入错误，5,280 条记录通过 CRC，30 个序号缺失。内核持续运行至约 399 秒，SpringBoard 在 34.262 至 397.386 秒间出现 17 次相同 SIGABRT。Wi-Fi 在 39.041 秒再次进入 RDDM，断言与第五版相同；AUX 返回状态 90。supplicant 已通过签名检查，但无线接口尚未完成初始化，进程仍退出重试。

用原始 21H461 dyld cache 的匹配符号定位，SpringBoard 栈落在 `SBApplicationController _loadApplications:remove:`，对初始化阶段取得的应用对象执行 `removeObject:` 时进入 CoreFoundation 异常路径。第六版的 `native-union-statfs-fsid.patch` 只改写 `statfs.f_fsid`，而 `getattrlist` 与 `fsgetpath` 的实际 mount/file-ID 映射未同步；后者仍通过 `mount_lookupby_volfsid` 查找真实卷。这会破坏文件身份往返，与空应用对象崩溃相符。第七版撤回该补丁，生成后的 XNU 源确认恢复原卷标识。是否消除手机崩溃仍待复测；原 ADT 身份、临时 KeyStore 状态和有签名/路径限制的 supplicant 启动规则保留。

Wi-Fi 根据同一份 [OnePlus CNSS2 启动流程](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/blob/6a196f79/vendor/qcom/opensource/wlan/platform/cnss2/main.c) 和 [QMI 描述表](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/blob/6a196f79/vendor/qcom/opensource/wlan/platform/cnss_utils/wlan_firmware_service_v01.c) 修正三处行为：

- 冷启动校准前先发送空的 antenna-switch 请求（0x47），再发送有效的零 antenna-grant（0x48，TLV 0x10/u64）。零值对应没有 modem coexistence 服务的初始授权；失败时停止，不继续校准。
- Peach/SM8750 不再上报标识非高通主机的 `HOST_CSTATE` 位，保留内部时钟和已实现的 PCIe global reset 能力。其他芯片路径保持原值。
- 复用现有 QMI 失败标志，在首次启动失败后阻止重复 FW_READY 清除它。迟到 CAL_DONE 也不能把失败启动变为成功。AUX 只保留实机已出现的状态 90 兼容处理；其他拒绝、发送错误和超时均停止启动。状态 90 的固件含义尚未完成硬件验证，该例外已在源码标明。

USB 继续使用已通过枚举和 USBMux 发现验证的 21H461 原生栈。连接状态不变时，DSTS 帧号仍不断变化，旧比较逻辑因此每秒写出快照。现在比较时仅排除 SOF 位 16:3，保留速率、链路、停机、FIFO 和所有故障状态；有实际变化时仍打印完整原始 DSTS。字段依据 [Linux DWC3 寄存器定义](https://github.com/torvalds/linux/blob/v6.12/drivers/usb/dwc3/core.h)。USB host fixture 检查帧号去重及每个其他位的保留，并通过原有时钟、PHY、复位、SMMU 和日志暂停检查。

手机保留在 Android；本轮只在开发环境工作。Trust、爱思设备信息、Wi-Fi 校准完成、扫描和联网仍需新镜像的实机测试。


第七份镜像已生成：`out/oneplus13t/boot/metal-main-local-io7-20261108/boot.img`，102,178,816 字节，SHA-256 `ac1785baaf119bd6b5e1a88b125566e68522295c3d7cab71b2709c1fc90af6f8`。最终内核为 128,819,200 字节，SHA-256 `644e2b798090e9c0870f3ec3051a87fa57be313ace9b3f6b3e78519689dc4438`；构建日志为 `/mnt/wsl/unixnu-build/artifacts/logs/usb-wifi-io7-final-20261108.log`。较早的 io7 中间构建未封装交付，最终镜像包含 AUX 错误边界修正。

WCN7850 和 19 个 Peach 场景共 20 项完整栈 ASan/UBSan 检查通过，包括 AUX 状态 90、其他拒绝、超时及重复通知。USB 硬件/日志检查、移动服务策略与 profile 隔离检查通过。完整 ARM64 内核编译、21H461 USB ABI 绑定和预链接通过。检查实际内核中的新请求/故障入口及 Data UUID，确认与 Run 42 签名 Data/trust 配对，561 个原始 launchd job、固件清单和原始 Apple trust 模块保持一致。FAT 逐文件、ADT `0x8011/12/1`、全部启动参数和 Android v4 容器读回通过；`packaging.log` 位于镜像旁。

GPU 仍为 342–734 MHz、85°C 常规控制和 105°C 紧急限制，`sysmem,nocb` 不变。日志仍每 3 秒写入此前已验证并获准使用的 32 MiB 预留区。D 盘 VHDX 约 38 GB，未到 80 GB 阈值，本轮构建没有失败。没有新云端内核任务，也没有重启、临时启动或刷写手机。下一次先验证桌面启动，再检查 lockdown/Trust 与 Wi-Fi，并在再次启动 UniXNU 前导出本轮日志。

源码快照为 `.ci-inputs/oneplus13t-integrated-sources-20261108-v33.tar.gz`（544,817 字节，SHA-256 `13349ed1c6a04d9dce2c085935cca91754b52e619171830a318f0a24a4605b83`），包含七仓库源码、已有测试和说明；已核对文件系统补丁删除、最终 QMI 故障处理及 USB 状态比较均在包内，不含手机固件或原始日志。


<a id="io7-device-20261116"></a>
### IO7 实机测试（2026-11-16）

19:59:43（Asia/Shanghai），用户确认 Fastboot 已连接并要求测试上次 IO7。重新核对镜像大小 102,178,816 字节、SHA-256 `ac1785baaf119bd6b5e1a88b125566e68522295c3d7cab71b2709c1fc90af6f8`、设备 `3B15BB01BAT00000`、`product=sun` 和 `is-userspace=no` 后，执行临时 `fastboot boot`。Sending 2.335 秒、Booting 0.337 秒均返回 OKAY，总耗时 3.050 秒，退出码 0。未刷写分区镜像；IO7 保留每 3 秒写入既有 32 MiB 预留区的日志配置。启动日志位于镜像目录的 `fastboot-boot-20261116-195943.log`。

用户确认已进入桌面，随后确认 Wi-Fi 开关无法打开或会自动关闭。IO6 的苹果 logo 停留在本次观察中没有重现；Wi-Fi 尚未恢复。用户提供 `USB s14 d0 irq315（增加） on1 dc80600000 ev0 f0`，表明进入线缆通知阶段、goOnBus 返回成功、控制器报告 on-bus、中断增加且没有 SMMU 故障标志；这组数值本身不证明主机枚举或数据服务成功。

20:01:11 和 20:02:27 的 Windows 检查未见 Apple USB 设备，首次 USBMux 列表为空，Apple Mobile Device Service 正在运行。20:04:01 再查时，`05AC:12AB` 的 Apple Mobile Device USB Composite Device 和 USB Device 均为 OK，确认本轮 USB 枚举成功。未根据检查间隔推断枚举延迟的原因。日志为镜像目录下 `usb-check-20261116-200113.log`、`usb-recheck-20261116-200242.log` 和 `usb-stage14-20261116-200415.log`。

20:05:00 的只读探针发现本机 USBMux DeviceID 4，连接 lockdown 端口 62078 返回 Result 0；随后的 QueryType 在 5 秒读取超时，未取得有效响应。日志为 `lockdown-check-20261116-200505.log`。本轮没有发起配对、启动数据服务或修改手机设置，Trust/爱思和实际数据传输仍未通过。

本次启动时没有合入新上游代码或重建镜像。用户随后回到 Android，日志导出和诊断结果见下节。


<a id="io7-log-20261116"></a>
### IO7 日志导出与故障定位（2026-11-16）

Android ADB 确认 PKX110、normal boot，普通 shell 为 uid 2000，`su` 只读查询为 uid 0。复用 `scripts/read-recovery-ufslog.py` 的 `collect`，仅以 `su -c` 包装其读取回调。`unixnu` 指向 `/dev/block/sda16`，起点 359430144 个 512 字节扇区、容量 134217728 个扇区，与 `board.toml` 一致；完整读取末尾 33,554,432 字节到 `out/oneplus13t/logs/ufslog-io7-20261116.bin`。未写入手机或改变运行状态。

现有 decoder 使用 `--from-file --no-export` 输出到 `out/oneplus13t/logs/decoded/20261116-200953-io7-20261116/`。头部为 boot_id `0x97ee188e`、ramoops run `0x756fad64`，149 轮、26 个有效槽、0 次写入错误，日志最后到约 402 秒。7,688 条记录全部通过 CRC，23 个序号缺失。离线解码器因没有同时采集的 RAM 对照而给出通用的旧日志提示；本次 run ID 与 IO6 不同，启动参数匹配 IO7，且记录了 IO7 新增的天线请求及其停止分支。保留原始窗口和解码结果。

Wi-Fi 的直接停点在 `merged.log:2373`：38.877 秒，`peach: qmi antenna switch refused: result 1 error 94`，随后 `calibration startup stopped: -22`。本地 Linux QMI 头将 94 定义为 `QMI_ERR_NOT_SUPPORTED_V01`。`tools/peach.py` 的 cold-boot 路径在 antenna-switch 失败后立即返回，因此本轮尚未发送 antenna-grant、CAL_REPORT 和校准 mode 7；没有记录到 IO5/IO6 的固件断言，不能据此认为原校准问题已修好。AUX 仍返回 90 并按既有兼容处理继续，TME-Lite 请求返回 83；当前终止本次启动的是天线切换拒绝。后续无线状态一直为 stage 2、scans 0、bss 0、frames 0，supplicant 签名检查通过后退出重试。

USB 的 `msgbuf.txt` 确认 AppleUSBMux 注册、480 Mbps High Speed、配置 1 和接口激活；几次停用时的统计均为少量读写、0 errors、0 short packets、0 dups。已有电脑侧证据确认 USBMux Connect 成功而 QueryType 无响应。`lockdownd` 在约 20.086 秒通过 exec 签名检查，所捕获记录中没有它的退出或崩溃，但缺少请求接收、读取等待和回复路径诊断，尚不能判定阻塞发生在端点传输还是服务处理。约 402 秒的捕获中也没有 SpringBoard 致命退出记录，与本轮桌面恢复一致。

下一步 Wi-Fi 应核对天线切换/授权在本机固件上的适用条件，同时保留其他错误的停止边界；USB 应补足枚举后传输与 lockdownd 请求处理的证据。本轮只读取、解码日志并更新记录，没有修改驱动或重建镜像。


<a id="combined-io8"></a>
### 第八版：可选天线共享与 USB 服务诊断（2026-11-16）

本轮以 11 月 16 日 IO7 实机日志为依据。Wi-Fi 在天线切换返回 94 后停止，尚未进入校准；USB 已枚举并接受 USBMux Connect，但 QueryType 无响应。候选继续使用 SM8750、iPadOS 17.7.11 / 21H461 和现有 GPU 配置。

重新核对 [OnePlus CNSS2 main.c](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/blob/6a196f79/vendor/qcom/opensource/wlan/platform/cnss2/main.c)：`cnss_request_antenna_sharing` 在切换失败后跳过 grant 返回，冷启动校准调用方忽略其返回值并继续发送 CAL_REPORT 和 mode 7。IO8 只对明确的 QMI 94 / NOT_SUPPORTED 采用兼容路径。switch 94 跳过 grant；grant 94 允许继续。其余拒绝和超时仍停止，CAL_REPORT 94 也停止。原有校准完成、重启及迟到通知保护保持。此改动修正 IO7 新增的阻断条件，旧校准固件断言是否仍出现需要实测。

合入 [Ath12kWifi 8f34d54](https://github.com/UniXNU/Ath12kWifi/commit/8f34d543beeb6fa9431b9dc3b534419c4f48d38c)：将 skb 共享信息和分配树节点放到缓存堆内存，DMA 区只存报文；合入 [5f7f5a8](https://github.com/UniXNU/Ath12kWifi/commit/5f7f5a8a9f02f7ab45ed10a2f226e348c519a838)：连接且有接收流量时每 30 秒输出接收环计数。Pagani 的 `nw_board.diagnostics` 保持零，不自动请求额外固件统计。没有引入 macOS ABI 或更换无线源版本。

USB 增加设备补丁 `phone-usb-service-trace.patch`，在 `pagani-usb=1` 下只记录 lockdownd 的 BSD socket/read/write/wait 调用进入和返回，包含 continuation 返回；每次启动最多 512 条加一条到限提示。记录线程、调用号、首项及第三项原始参数、错误码和返回值，不读取缓冲区内容、不改变返回值。未配对的进入记录可定位阻塞调用；没有记录不能排除 Mach IPC 或用户态初始化阻塞。主仓构建脚本把 `systemcalls.o` 加入 bootstrap 后的强制重编译集合，避免诊断被首轮关闭宏的对象覆盖。此轮 USB 修改用于定位超时，尚未确认其根因。检查过 QcomDwc3 `a3bb375` 的 UCSI 数据角色新接口，与本机当前设备模式无直接对应，未引入。

已通过 WCN7850 加 22 个 Peach 场景的完整栈 ASan/UBSan 检查；新增 switch/grant 不支持场景继续完成校准及重启，CAL_REPORT 不支持场景保持失败。缓冲区、mainline runtime、EAPOL、runtime、锁、RX rate、control、crypto 和 supplicant 共 9 组现有回归通过。USB 硬件模型、服务策略与新诊断边界检查通过。工作区缺少完整无线依赖，检查改用已有隔离构建环境；新增诊断夹具在当前 sandbox 运行时关闭不兼容的 LeakSanitizer，ASan/UBSan 保留。完整 ARM64 构建和镜像封装结果如下。


完整 ARM64 内核、组件编译和预链接通过，日志为 `/mnt/wsl/unixnu-build/artifacts/logs/usb-wifi-io8-20261116.log`。内核 SHA-256 为 `2922b7d9643836e9ebb4dbd4a567fe0e1cea7fbc8b96dbec87d02d214e01f23e`，保存于 `/mnt/wsl/unixnu-build/artifacts/local-io8-20261116/kernel/`。实际内核包含天线不支持兼容消息、接收环日志和 `[usbmux]` 服务诊断入口。构建的 21H461 USB ABI 审核通过；bootstrap 的缺组件链接阶段按现有流程生成编译记录，生产链接和预链接均返回成功。

第八份镜像为 `out/oneplus13t/boot/metal-main-local-io8-20261116/boot.img`，102,178,816 字节，SHA-256 `fbf0e82b39d5127c877ac625d03101a2790a4bf52bc71e1fe3083addea47beb3`。配对 Run 42 Data UUID `E88AC71F-AF0E-485A-9077-4F7D81E3DC45`；Data/trust 与本轮已实测的 IO7 镜像内容逐字节一致，压缩 Data 的大小和 SHA-256 也与原构建报告相符。FAT 内核/Data/trust 回读、wlan ADT、全部候选启动参数和 Android v4 容器回读通过，`packaging.log` 位于镜像旁。

保留 IO7 镜像。新镜像仍沿用已测 UEFI/stock DTB、4 GiB 内存窗、`sysmem,nocb`、GPU 342–734 MHz / 85°C 常规温控 / 105°C 紧急限制，以及每 3 秒写入既有 32 MiB 预留区的日志配置。本轮构建完成时 D 盘 VHDX 为 38,759,563,264 字节，未到 80 GB 阈值。源码快照为 `.ci-inputs/oneplus13t-integrated-sources-20261116-v34.tar.gz`，用于保存七仓库本地集成状态；没有推送或触发新云端构建，也没有操作手机。

下一次临时启动后先确认桌面，再测试 Wi-Fi 开关和扫描、USBMux QueryType 与 Trust；回 Android 后导出该次日志，对照天线兼容消息、校准结果和 lockdownd 调用记录。IO8 的旧校准断言、USB 查询超时和实际网络功能均尚未完成实机验证。


<a id="io8-device-20261116"></a>
### IO8 临时启动（2026-11-16）

用户确认 Fastboot 已连接后，22:15:24（Asia/Shanghai）重新核对 `3B15BB01BAT00000`、`product=sun`、`is-userspace=no`，以及 IO8 镜像大小和 SHA-256，与交付记录一致。执行临时 `fastboot boot`，Sending 2.334 秒、Booting 0.337 秒均 OKAY，总耗时 3.103 秒，退出码 0。未刷写分区镜像；镜像保留既有 32 MiB 预留区的诊断日志配置。日志为镜像目录中的 `fastboot-boot-20261116-221524.log`。

22:16:22 的 Windows 检查尚未发现 Apple USB 设备，Apple Mobile Device Service 为 Running，USBMux 列表为空，因此尚不能发送 lockdown 查询。检查日志为 `usb-check-20261116-221638.log`。

22:17:43 复查已枚举 `VID_05AC&PID_12AB`，Apple Mobile Device USB Composite Device 和 USB Device 均为 OK。USBMux 返回预期 UUID `F7C1658A-18B3-5D6D-B117-2E04FDC378ED`，DeviceID 为 6；连接 lockdown 端口 62078 返回 `Number=0`。发送只读 `QueryType` 后，读取响应长度在 5 秒接收超时处失败。日志为 `usb-recheck-20261116-221804.log`。因此本轮确认枚举及 USBMux Connect 成功，IO7 的 QueryType 超时仍复现，尚未测试 Trust 或配对。

用户随后确认手机正常开机，但 Wi-Fi 仍无法打开，并已回到 Android 连接电脑。本次日志已按下节导出；USB 查询超时的阻塞位置尚未确定。


<a id="io8-log-20261116"></a>
### IO8 日志导出与故障定位（2026-11-16）

Android ADB 确认 PKX110、normal boot，复用 `scripts/read-recovery-ufslog.py` 的 `collect`，以 `su -c` 包装读取回调。通过 root、`unixnu` 节点和分区起点/容量检查后，完整读取末尾 33,554,432 字节到 `out/oneplus13t/logs/ufslog-io8-20261116.bin`。本次导出只读，没有写入手机或改变其运行状态。

离线解码目录为 `out/oneplus13t/logs/decoded/20261116-222648-io8-20261116/`。boot_id 为 `0x10419963f`、ramoops run 为 `0xee07c63d`，151 轮、44 个有效槽、0 次写入错误；12,698 条记录全部通过 CRC，序号 1 至 12,698 连续，最后一条在 374.600 秒。decoder 未提供同时采集的 RAM 对照，因此显示通用的旧日志提示；本次 run 与 IO7 不同，并包含 IO8 新增的天线兼容消息和 lockdownd 调用记录，可确认候选代码实际运行。

Wi-Fi 的 IO7 阻断已解除：`merged.log:2651` 起，38.528 秒仍收到 antenna switch error 94，随后打印 `antenna sharing unsupported; continuing calibration without grant`；38.530 秒打印 `qmi calibration report done`。38.690 秒进入 MHI RDDM，故障区 `0+0x308` 记录 `cmnos_assert_patched.c:604:0x8Asserted in:0x1a9046c:0x1a90c80, line#192`，与已保存的 IO5 故障文本一致。48.530 秒 mode 7 请求超时 `-110`，冷启动停止。无线仍为 stage 2、扫描/BSS/帧均为零，与用户无法开启 Wi-Fi 的反馈一致。AUX 请求仍返回 90，TME-Lite 请求仍返回 83；它们与断言的因果关系尚未确定。其他 dump 内静态 assertion/AUX 字符串不作为本次崩溃原因。

USB 方面，Windows 枚举及 USBMux Connect 成功、QueryType 超时的结果已记录在上一节。`msgbuf.txt` 仍有 High Speed、配置 1、接口激活及反复停用/重枚举；可见统计均为少量读写、0 errors、0 short packets、0 dups。这些计数不能证明 QueryType 已交付服务。lockdownd（pid 70）在 19.029 秒通过签名检查；新增诊断共 170 条，即 85 对进入/返回，全部返回 `err=0`，没有未配对调用，也未达到 512 条上限。按实际 21H461 构建的 syscall 头映射，调用为 read 5 次、read_nocancel 4 次、write 33 次、close 22 次、close_nocancel 15 次、kevent_qos 6 次。多数发生于 19.030 至 26.062 秒，之后直到 345.562 秒关机阶段才再出现一对 kevent_qos；345.571 秒 lockdownd 正常退出。

本次没有记录到 lockdownd 的 socket/bind/listen/accept/recv 调用，也没有查询期间的 read/write。现有诊断不覆盖 Mach IPC、ioctl、工作队列等待和完整用户态调用栈，读写 fd 也未标注文件类型，因此不能把早期 read/write 认作 USB 请求，或据此判定服务监听已建立。后续 USB 应定位 lockdownd 的初始化/等待栈及 AppleUSBMux 到服务的请求交接；Wi-Fi 应围绕相同的校准固件断言核对 Peach 的固件、板级数据和原厂校准前置流程。本轮完成日志采集、分析及记录更新，没有修改驱动或生成下一版镜像。


<a id="combined-io9"></a>
### IO9：参考实现核查与候选修复（2026-11-16）

IO8 已进入桌面，USB 枚举和 USBMux Connect 成功，但 QueryType 超时；Wi-Fi 在 CAL_REPORT 成功后进入 RDDM。此次针对这两个剩余故障核查最新参考仓库，保留同一 iPadOS 17.7.11 / 21H461 ABI。

- [Galaxy Tab S7+ USB 记录](https://github.com/rui12366B/UniXNU-gts7xlwifi/blob/88b34f97100a01aab4ea6b86dc9c748b2114c382/docs/usb-plan.md) 的 main7 已在 21H461 返回 QueryType；其 [启动策略](https://github.com/rui12366B/UniXNU-gts7xlwifi/blob/88b34f97100a01aab4ea6b86dc9c748b2114c382/package/BootWatchdogPolicy.c) 禁用了反复退出的 `com.apple.fairplayd.A2`。本机 IO8 也观察到该服务退出并每 10 秒重启。该实现提供可测试的策略先例，但记录没有证明禁用 FairPlay 单独解决了 QueryType。
- [UniXNU-qemu](https://github.com/xVanTuring/UniXNU-qemu/blob/97b75b1f63c6b7e895cd7646029db741d5fe5488/README.md) 记录 lockdownd 无超时地等待 MIG 1203，怀疑服务器是缺少内核扩展的 FairPlay 服务。它没有提供已验证的修复；本机仅有 BSD 调用跟踪，尚未确认等待的是同一个 Mach 请求。
- [SnapQCC2072](https://github.com/Snapintosh/SnapQCC2072/tree/244d5c7f4117bf42c5b1276a23d5b53aecff2895) 的扫描/连接实现使用不同芯片及平台，未找到可直接移植到 Peach 冷启动校准的修复。同机型 pagani-linux 仍有 bring-up 假设；其空 M3 路径与本机 Android 的 M3 加载记录不一致，因此未照搬。
- [OnePlus CNSS2 QMI](https://github.com/OnePlusOSS/android_kernel_modules_and_devicetree_oneplus_sm8750/blob/6a196f79/vendor/qcom/opensource/wlan/platform/cnss2/qmi.c) 在 SMMU stage-1 开启时通过 `ddr_range` 上报 IOVA 范围。本机采用 bypass 和独立 DMA 池；IO9 将同一协议字段适配为实际总线地址和池长度。这是针对主机内存传输故障的候选，尚未证明缺少该字段就是根因。

只读核对 Android 当前 ODM 的 `peach/bdwlan.elf` 和 `regdb.bin`，它们与既有 Data 输入哈希一致。没有用 modem 目录中尺寸不同的同名板级文件替换 ODM 输入。对原机 `amss20.bin` 的 Hexagon 反汇编显示，IO8 的 `0x1a9046c:0x1a90c80` 断言位于一次 52 字节 ELF 头传输：调用 `0x1222f28` 返回非零后触发第 192 行断言，返回值写到 `0x1b327bc`。这支持继续检查主机内存传输；目前不能据此断定 RF 校准算法出错。固件和诊断字符串表只保留在私有输出目录。

Wi-Fi 在 HOST_CAP TLV `0x1f` 中上报 `gDma->bus` / `gDma->bytes`，并补齐上游描述符缺失的两个 u64 嵌套编码项；剩余两个范围为零。`nw_board_dma_range` 的默认弱实现不上报范围，只有 Peach 使用这条路径。保持 M3、AUX、天线兼容、校准、板级数据和电源时序的原设置。日志新增 `peach: host DDR start ... size ...`。

USB 新增 `phone-usb-launch-policy.patch`，只在 `pagani-usb=1` 且既有 GPU addon 启动准备流程开启时运行。它在 launchd 之前读取 RAM Data 的 XML `disabled.plist`，保留原条目并禁用 `com.apple.fairplayd.A2`，写入临时文件并同步后原子替换。未知格式、超长输入或 I/O 失败保留原文件，并打印 `usbmux: FairPlay launch policy status ...`。此策略抑制当前无法正常运行的 FairPlay 服务；它没有实现 FairPlay/DRM，依赖该服务的功能仍不可用。

主机验证：WCN7850 加 22 个 Peach 完整栈场景通过 ASan/UBSan，检查 host capability 的实际编码及三个范围槽；USB 策略测试覆盖门控、保留其他键、重复应用、格式/容量拒绝，以及读、写、替换失败。命令为 `bash tools/peach-sim.sh out/sim-io9` 和 `ASAN_OPTIONS=detect_leaks=0 python3 scripts/test-usb-launch-policy.py`。首次完整编译发现 XNU 不提供 libc 的 `strstr`；改用内核的 `strnstr` 并重新通过策略测试，失败缓存已清理。随后对中间内核做符号检查，发现协议栈命名空间规则把新回调变为 `_nwk_nw_board_dma_range`，导致板级强实现未被调用；已将回调加入 `KEEP` 和强符号要求，并增加拒绝重命名板级回调的归档检查，重新构建。中间镜像未用于手机。最终构建和读回结果如下。此次没有启动手机、刷写分区或推送代码。


最终完整 ARM64 内核和预链接通过，日志 `/mnt/wsl/unixnu-build/artifacts/logs/usb-wifi-io9-20261116-final.log`，内核 SHA-256 `c11ab0631162e2495ce7df9e8a08b49dc75c1338b647fe2bdebad9a972162311`。实际 `ath12k_qmi.nwk.o` 引用 `_nw_board_dma_range`，最终内核仅有一个同名强实现，且没有 `_nwk_nw_board_dma_range`。板级归档的符号检查也通过。此检查覆盖主机模拟没有运行的命名空间和链接步骤。

最终镜像为 `out/oneplus13t/boot/metal-main-local-io9-20261116/boot.img`，102,182,912 字节，SHA-256 `f9ae8fed8619e6bec1ffa0146d019ad527bdffd978803da92fad85bb9a2ca71c`。中间镜像已替换，IO8 对照镜像保留。Run 42 Data/trust、UUID `E88AC71F-AF0E-485A-9077-4F7D81E3DC45`、已测 UEFI/DTB 和候选启动参数保持一致；检查额外确认 `sheng-gpu-addon=1`，使启动策略调用所在流程生效。FAT 内核/Data/trust 回读、wlan ADT、启动参数和 Android v4 容器回读通过，记录在镜像旁的 `packaging.log`。源码快照 v35 保存七仓库源码，不含原机固件或运行日志。

下一轮临时启动后，先确认 `FairPlay launch policy status 0` 和 `peach: host DDR start 0xc0000000 size 0x3000000`，再测试 USBMux QueryType、Trust，以及 Wi-Fi 开关、扫描和连接。仍需观察校准完成与任务模式是否建立。构建交付时 IO9 尚未实机启动；后续测试见下节。FairPlay 本身未实现，其依赖功能也不在本轮修复范围。


<a id="io9-device-20261116"></a>
### IO9 临时启动（2026-11-16 至 17 日）

用户确认 Fastboot 已连接并允许测试后，23:58:54（Asia/Shanghai）重新核对最终 IO9 的 102,182,912 字节和 SHA-256 `f9ae8fed8619e6bec1ffa0146d019ad527bdffd978803da92fad85bb9a2ca71c`，以及设备 `3B15BB01BAT00000`、`product=sun`、`is-userspace=no`。临时 `fastboot boot` 的 Sending 2.335 秒、Booting 0.336 秒均 OKAY，总耗时 3.108 秒，退出码 0。没有刷写分区镜像。日志为镜像目录的 `fastboot-boot-20261116-235854.log`。

23:59:59 开始的首次 Windows 检查没有发现 Apple USB 设备，Apple Mobile Device Service 为 Running，USBMux DeviceList 为空；尚未建立 lockdown 连接或发送 QueryType。日志为 `usb-check-20261117-000016.log`。这是启动过渡期结果，桌面、Wi-Fi 和后续 USB 状态待确认。


00:01:36 的复查发现 `05AC:12AB`，Windows 的 Apple USB Composite Device 和 USB Device 状态均为 OK。USBMux 按预期 UUID 发现 DeviceID 17，连接 lockdown 端口 62078 返回 0；QueryType 首次返回 `Type=com.apple.mobile.lockdown`。这确认 IO9 本次启动已越过 IO7/IO8 的查询超时，尚不能据此认定 Trust 配对或文件传输可用。日志为 `usb-recheck-20261117-000151.log`。继续只读查询基本系统字段；Wi-Fi 和手机端界面等待观察。


00:02:35 再次建立独立 USBMux 连接，QueryType 仍成功；随后连续 GetValue 返回 `ProductVersion=17.7.11`、`BuildVersion=21H461`、`ProductType=iPad7,1`。`ActivationState` 返回明确的 `GetProhibited`，未读取到激活状态。没有发送 Pair/StartSession 或改写设置。日志为 `usb-values-20261117-000251.log`。两次独立连接及连续请求说明本次启动的 lockdown 查询路径已恢复；Trust 配对、文件传输和 Wi-Fi 仍未完成验证，桌面状态等待用户确认。


### IO9 爱思超时与连接稳定性复查（2026-11-17）

用户随后反馈：爱思助手读取信息提示连接设备超时，Wi-Fi 仍无法开启；手机仍运行 IO9，未出现“信任此电脑”。用户还观察到设备管理器中的 Apple USB Device/Composite Device 反复出现、消失。此前 QueryType/GetValue 成功只证明基本请求曾经可用，不能代表爱思配对和持续连接已经通过。

00:16:20 的主机检查没有发现目标 USB 设备，标准 Apple Lockdown 目录下也没有该 UUID 的配对记录；未读取其他设备记录或任何私钥。00:17:40 重新出现 DeviceID 32，QueryType 和无 Key 的 GetValue 成功，返回公开属性字典；探针仅保存键名。00:19:16 再次没有目标设备。00:20:26 快速探针捕获 DeviceID 37，QueryType 及配对前的 `DevicePublicKey` 查询成功，后者返回 data 类型、596 个编码字符，仅记录类型/长度，没有保存内容。对应日志为镜像目录下的 `i4-state-20261117-001635.log`、`i4-query-20261117-001755.log`、`i4-public-key-20261117-001929.log` 和 `i4-public-key-retry-20261117-002025.log`。

这些结果确认存在反复断开/重枚举，且连接窗口内公开属性与公钥查询可用。爱思自身具体在哪个请求中断尚未捕获；没有发出 Pair、StartSession 或修改设置。标准 lockdown 将查询、配对、会话和启动服务分成独立操作，可参考 [libimobiledevice 接口](https://docs.libimobiledevice.org/libimobiledevice/latest/lockdown_8h.html)。本次公钥查询成功也不足以证明 Trust 流程正常。

Wi-Fi 的 DMA 范围候选没有恢复用户可见功能；需要导出 IO9 本轮日志确认新范围声明是否生效，以及固件是否仍在相同地址断言。此时尚未读取本轮手机侧日志，不能沿用 IO8 的断言作为 IO9 已确认根因。


00:21:31 起只订阅 USBMux Listen 事件 40 秒，收到初始 `Attached DeviceID=37`，这段窗口没有新的 Detached/Attached。日志为 `usb-events-20261117-002211.log`。因此不把重枚举描述为持续或固定周期故障；触发条件可能与主机访问、设备状态或物理链路有关，仍需本轮手机日志定位。电脑侧未对手机发起配对、重置或设置改动，下一步等待返回 Android 后读取持久化日志。


<a id="io9-log-20261117"></a>
### IO9 日志：DDR 范围断言与 USB 线缆状态切换（2026-11-17）

用户回到 Android 后，核对 ADB 序列号、PKX110、normal boot、root 权限及 `unixnu` 分区几何，复用 `read-recovery-ufslog.py` 的只读采集函数，读取末尾 33,554,432 字节到 `out/oneplus13t/logs/ufslog-io9-20261117.bin`。离线命令为 `python3 ../UniXNU-OnePlus13T-reference/tools/gpu-test-loop/read-ufslog.py --from-file out/oneplus13t/logs/ufslog-io9-20261117.bin --no-export --label io9-20261117 --runs out/oneplus13t/logs/decoded`，输出目录为 `20261117-002532-io9-20261117/`。本次没有写入手机。

boot_id 为 `0x87af7464`，ramoops run 为 `0xbb219083`；511 轮、73 个有效槽、0 次写入错误。23,062 条恢复记录全部通过 CRC，但序号 362、370 至 376 共八条缺失，不能称为序号完整。最后记录在 1427.195 秒。decoder 缺少同次 RAM 对照而给出通用旧日志提示；本次 run 与 IO8 不同，且包含 IO9 新增的实际 DDR 范围输出。

Wi-Fi 在 38.796 秒打印 `peach: host DDR start 0xc0000000 size 0x3000000`（`merged.log:2625`），38.950 秒进入 RDDM。故障文本为 `Asserted in:0x189d180:0x1a94f48, line#3142`（`merged.log:2654`），不同于 IO8 校准后的第 192 行。此次没有进入 antenna/CAL_REPORT 流程，不能将新断言解释为已通过原有失败点。

对相同原机 `amss20.bin` 的 Hexagon 指令核查显示，`0x189d128` 起遍历三个范围槽，跳过 start 或 size 为零的项，在 `r19:18` 中计算最大 `start + size`。`0x189d164` 将比较值置为 `0x00000000b0010000`，`0x189d16c` 比较上界；不相等时以 `0xc46`（3142）调用断言函数，返回地址正是 `0x189d180`。IO9 的上界是 `0xc3000000`，因此新增范围与这版固件的固定检查冲突。精确反汇编保存为解码目录的 `firmware-ddr-assert-disasm.txt`。这是 IO9 引入的更早阻断；IO8 的 ELF 头传输失败仍未解决。后续应先撤回 bypass 模式下的范围声明，再依据真实 SMMU/IOVA 映射处理旧失败，不能仅伪造一个符合断言的范围。原厂 CNSS2 仅在 SMMU stage-1 启用时发送该字段，现有 bypass 适配不成立。

USB 共记录 23 次连接状态转换（含初次连接）、22 次断开状态转换，最终 on/off 为 23/22。第一次断开在 306.279 秒，最后一次在 1407.905 秒；每次均先出现 `stage=14 detail=0`，随后进入调用 `cableDisconnect()` 后的 stage 12，再重新连接。可见的断开快照含 PMIC `rt=0x01` 或 `0x04`；常见连接值为 `0x11`，也出现 `0x18`、`0x13`。读失败以 cable=-1 标记且保留 previous，不直接触发断开。日志证明断开由线缆状态判断路径发起，不能证明实际发生了 22 次物理拔线。

`PaganiUsb.cpp` 每 250 ms 读取 PMIC 0x729 的 0x10，按 `(rt & 0x14) == 0x10` 分类；单次结果变化即进入切换，没有连续样本确认。当前 `sheng-log=1`、日志周期 3000 ms，使 `UsbLogHold.begin()` 在调用连接/断开前等待 3500 + 1000 ms；等待后仍沿用旧采样。多数日志也显示断开决定与下一次连接决定相隔约 4.76 秒。此时延会放大短暂异常并延后状态处理，符合主机重枚举现象；真实 VBUS/PD 波动、采样问题或物理链路因素仍需区分。没有证据把全部掉线归因于爱思，也未捕获爱思具体失败的请求。检查过电池线程的共享 observer 可能性：本次 mode=1、pmic survey=1，`pagani_battery_mode_pmic(1)` 返回 0，未开启重复 charger observer 读，不能将它认作本轮冲突来源。

lockdownd 记录达到 512 条上限：256 对调用全部有返回，均 `err=0`，45.799 秒打印 `syscall trace limit reached`。与 IO8 不同，本轮包含 socket/bind/listen/accept 等调用，和主机基础查询成功一致；跟踪在后续爱思测试前已结束，不能据此判断配对是否成功。恢复日志未保留 `FairPlay launch policy status`，也未见 `fairplayd.A2` 启动/退出循环；后者与候选策略一致，但不能替代缺失的状态返回值。

本轮完成只读采集、断言/调用路径分析和记录更新，没有修改驱动、重建镜像或推送代码。IO9 保留为本次失败证据；USB 稳定性、Trust/爱思及 Wi-Fi 均未通过功能验证。


<a id="combined-io10"></a>
### IO10：撤回不兼容范围，确认线缆状态后切换（2026-11-17）

根据 IO9 日志修正两处已确认的代码问题，目标仍为 PKX110、iPadOS 17.7.11 / 21H461。按用户要求，本轮完成主机回归、构建和打包，手机测试留待用户有时间时进行。

Wi-Fi 删除 IO9 的 HOST_CAP DDR 范围发送、嵌套描述符和只服务于它的 `nw_board_dma_range` 回调，同时清理声明、弱默认、板级实现、构建导出要求和模拟桩。保留已有 `nw_board_option` 命名空间检查。Peach 和 WCN7850 完整栈回归检查 `ddr_range_valid` 未置位，防止把 bypass 物理内存池再当作 stage-1 IOVA 范围发送。此修改撤回导致第 3142 行断言的新增行为；IO8 的 ELF 头传输失败仍未解决，不能承诺 Wi-Fi 可用。

USB 使用同一现有 250 ms 轮询，要求连续三个有效且一致的采样才调用 cableConnect/cableDisconnect。反向采样或读失败清空待确认计数，已确认的连接状态保持；最早在首个新状态样本约 500 ms 后切换，实际还受线程调度影响。初始化阶段继续使用 UFS 日志保护；日常线缆通知移除 `LogHold` 的 4.5 秒等待，第三个采样确认后直接执行通知，避免沿用等待前的状态。既有快照增加 `stable`，区分原始采样 `cable` 与已接受状态。没有更改 PMIC 写入、电源/PD策略、USB ABI 或原有错误返回。

主机回归：`ASAN_OPTIONS=detect_leaks=0 python3 drivers/PaganiUsb/Test/check-pagani-usb-host.py` 通过 ASan/UBSan，覆盖孤立/交替读数、连续两次异常后恢复、读失败打断确认、稳定拔插和初始无连接；同时保留时钟、PHY、复位、VBUS、SMMU 所有权与日志保护检查。`bash tools/peach-sim.sh out/sim-io10` 在隔离构建环境通过 WCN7850 加 22 个 Peach 场景，日志 `/mnt/wsl/unixnu-build/artifacts/logs/wifi-io10-sim.log`。实际内核使用同样的 CableState 实现；源码检查限制 worker 只保留启动等待和 250 ms 轮询，不再引入 LogHold。

完整 ARM64 内核构建和预链接通过，使用既有六线程、80 GB 限制的隔离环境，日志 `/mnt/wsl/unixnu-build/artifacts/logs/usb-wifi-io10-20261117.log`。最终内核 SHA-256 为 `6fafbcbff1b91d4ef284efecd83cd4a52c11225591e2ad80c42fdadcf2d886d0`。九个变更源码文件与隔离构建输入逐字节一致，候选 `.config` 与 IO9 一致；最终内核含新 `stable` 快照格式，已无 DDR 输出/回调，并保留唯一的板级 option 回调。USB 原始 21H461 ABI 检查通过。

镜像保存为 `out/oneplus13t/boot/metal-main-local-io10-20261117/boot.img`，102,178,816 字节，SHA-256 `f46c8e9553ee8d286b04ec342b3f02edb7e5092b7269298def00c283ec586a7e`。Run 42 Data/trust 和 UUID、UEFI/DTB、GPU 与其他候选参数沿用 IO9。FAT 内核/Data/trust 逐字节读回、wlan ADT、启动参数、已测 UEFI/DTB 和完整 Android v4 容器读回全部通过，结果在镜像旁的 `packaging.log`。源码快照为 `.ci-inputs/oneplus13t-integrated-sources-20261117-v36.tar.gz`，包含七仓库源码，不含原机固件或运行日志。旧镜像保留。

本轮没有操作手机、提交或推送代码。IO10 的主机回归、编译及打包已完成；稳定 USB、实际拔插、Trust/爱思和 Wi-Fi 均等待用户安排实测。仍需处理 IO8 的 ELF 传输失败，并区分 PMIC 状态变化的硬件与读取来源。


<a id="io10-device-20261117"></a>
### IO10 临时启动与连续 USB 查询（2026-11-17）

用户确认 Fastboot 已连接并允许测试后，00:56:22（Asia/Shanghai）重新核对最终 IO10 的 102,178,816 字节及 SHA-256 `f46c8e9553ee8d286b04ec342b3f02edb7e5092b7269298def00c283ec586a7e`，并核对序列号 `3B15BB01BAT00000`、`product=sun`、`is-userspace=no`。一次临时 `fastboot boot` 的 Sending 2.348 秒、Booting 0.337 秒均 OKAY，总耗时 3.054 秒，00:56:25 完成。没有刷写分区镜像，日志为镜像目录的 `fastboot-boot-20261117-005622.log`。

00:57:47 的只读检查发现 `05AC:12AB` 和运行中的 Apple Mobile Device Service，USBMux 发现预期 UUID 对应的 DeviceID 1。连接端口 62078 返回 0，QueryType 返回 `com.apple.mobile.lockdown`；连续 GetValue 读回 `17.7.11 / 21H461 / iPad7,1`。ActivationState 返回明确的 `GetProhibited`，未读取到激活状态。日志为 `usb-values-20261117-005746.log`。

00:59:00 开始的第二次检查确认 Apple USB Composite Device 和 USB Device 均为 OK，仍为 DeviceID 1。重新建立独立 USBMux/lockdown 连接并成功 QueryType 后，在同一连接上每五秒读取 ProductVersion，共 12 次，全部返回 17.7.11。首个响应为 00:59:15.661，最后为 01:00:10.781，相隔约 55.12 秒，没有超时或重建连接。日志为 `usb-continuous-20261117-005900.log`。

并行 USBMux Listen 从 00:57:29 持续到 01:00:29，00:57:57.705 收到唯一一次 `Attached DeviceID=1`，随后约 151.58 秒没有 Detached 或新的 Attached。日志为 `usb-events-20261117-005728.log`。这是三分钟监听窗口内的有限稳定性证据，不能推断长期稳定或实际拔插行为已经通过；IO9 也曾有较短的无掉线窗口。

未发送 Pair、StartSession 或修改手机设置。本轮电脑侧确认两次独立 QueryType、基本字段和同一连接的 12 次持续查询成功。手机桌面、Wi-Fi 开关/扫描、Trust 及爱思表现仍等待用户反馈；尚未采集本次手机侧日志，不能确认 Wi-Fi 第 3142 行断言已在实机消失，或原有 ELF 传输失败已解决。


<a id="io10-peer-research-20261117"></a>
### IO10 用户反馈与其他设备排查过程（2026-11-17）

用户确认 IO10 仍没有信任弹窗，爱思在插线后显示连接设备中，最终超时；Wi-Fi 仍无法启动。此前基础查询及短时连接监听通过的结论保留，完整配对和联网仍失败。本轮按用户要求查询公开仓库，没有启动手机、修改驱动、重建镜像或推送；IO10 手机侧日志尚待回到 Android 后导出。

通过 GitHub API 核对仓库 HEAD，并读取固定版本的原始文档和相关源码。主要结果：

- **小米 Pad 6S Pro / sheng，USB 已实机配对。** [porting.toml，0eea3a2](https://github.com/UniXNU/UniXNU-sheng/blob/0eea3a200aa426ab282b61a956c8013deb74b68a/porting.toml) 的 usb evidence 记录屏幕接受 Trust、Mac 的 AMDeviceValidatePairing 和 AMDeviceStartSession 成功；对应 QcomDwc3 为 iPadOS 27 / 24A446。其排查指出 SpringBoard 的 BaseBoard 检查会比较通知发起进程可执行文件与 `/System` 的 `statfs.f_fsid`。SystemOS union 的编号不同会造成无弹窗的 UserDeniedPairing；还需要与机型匹配的 chip-id/board-id/security-domain，以及锁状态 3。我们的身份和锁状态配置已有对应设置，但此前只改 statfs 编号的补丁与 IO6 SpringBoard 循环有关，不能直接重新启用。当前仍未捕获 IO10 的 Pair 返回值，不能把该案例当作本机根因已经确认。
- **Galaxy Tab S7+ / gts7xlwifi，与本机同为 17.7.11 / 21H461。** [usb-plan.md §4.5，88b34f9](https://github.com/rui12366B/UniXNU-gts7xlwifi/blob/88b34f97100a01aab4ea6b86dc9c748b2114c382/docs/usb-plan.md#45-main7-result-and-step-3-pairing-prep-2026-11-11) 记录枚举与 QueryType/GetValue 成功，并准备机型身份、MG 缓存重建、可选 `t970-fsid=1` 和 `aks-sls=3`。这些配对改动在文中仍是 Prepared，未记录配对成功；其 fsid 补丁同样只改 statfs，不能证明解决了本机文件身份往返问题。
- **realme RMX3551，原生 lockdownd 曾卡住。** [services140](https://github.com/Axiang-dev/UniXNU-rmx3551/blob/de4d4e1557eef3e16fe1f70cfec641979131f440/migration/ipados18/services140-native-lockdown-audio-volume.md) 先把 daemon 修正到 root/wheel，但 QueryType 仍超时。[services141](https://github.com/Axiang-dev/UniXNU-rmx3551/blob/de4d4e1557eef3e16fe1f70cfec641979131f440/migration/ipados18/services141-native-usb-pcm.md) 根据 Data 日志定位到 UseRaptorCerts 后的可选 FairPlay/CESM 硬件初始化，对特定 22H374 二进制作本机适配，之后真实 QueryType/GetValue 成功；Finder 完整配对仍未证实。我们的 IO10 已越过基础查询阶段，该二进制修改也不适用于 21H461，不能直接移植。
- **小米 Pad 8 Pro / piano，与本机同为 SM8750、Peach/WCN7860（17cb:110e），已有实际联网记录。** [README，d4a2920](https://github.com/lenzhang/UniXNU-xiaomipad8pro/blob/d4a292050cf8085915854ebeb244c177d7ed6316/README.md) 记录 WPA2、DHCP、DNS、HTTPS、睡眠和固件崩溃后的重连；macOS 菜单联网仍有缺口。[wifi.md](https://github.com/lenzhang/UniXNU-xiaomipad8pro/blob/d4a292050cf8085915854ebeb244c177d7ed6316/docs/drivers/wifi.md) 逐轮记录 BHI 拒绝、进入 mission mode 后 RDDM、QRTR 接收环及 RESUME_TX 错误、扫描断言和接收缓冲不足的排查。成功启动采用 32 位 IOVA 窗口、完整预启动步骤，并把同步日志移出固件启动线程；其文档以三次启动说明长日志阻塞消除后不再出现原先约两秒内的 RDDM。后续 line 488 的扫描断言与本机 IO8 的 line 192 ELF 传输断言不同。

直接核对 piano 的 [WifiWlfw.h](https://github.com/lenzhang/UniXNU-xiaomipad8pro/blob/d4a292050cf8085915854ebeb244c177d7ed6316/package/PianoWifi/WifiWlfw.h)：它按 regdb、BDF、M3/PHY、AUX、QDSS、FW_READY 顺序推进，M3/AUX 使用固件可达窗口中的地址；host-cap 不发送 DDR range，也没有我们的 CAL_REPORT + mode 7 校准阶段。它使用的固件和板级文件与 13T 不同，不能据此直接跳过本机校准、复制能力位或替换固件。该实现比不同芯片的 QCC2072 更适合作底层顺序和 DMA 证据的对照。

另检查了 RetroidPocket/Armada 的 DDR range 与 cold-boot 补丁。其 [814e706](https://github.com/RetroidPocket/linux/commit/814e706988b98ca39714133980021b39ae3f7403) 明确用于 WPSS/icnss2，结合实际 IOVA 和固定 MSA 区，并含 GPIO 中断配置；不能作为把普通 bypass DMA 池再次声明成 DDR range 的依据。

下一次取到 IO10 日志后，先确认 USB 是否还重枚举、Pair 是否到达通知/锁状态检查，以及 Wi-Fi 是否回到原来的 ELF 传输断言；再针对文件身份一致性与 piano 的 M3/AUX 地址、启动时序作最小差异验证。当前只确定了可借鉴的实现与排查路径，未确认这两项故障已修复。


<a id="io10-log-20261117"></a>
### IO10 Android 日志导出与故障核对（2026-11-17）

用户确认 Android 已连接后，ADB 核对 PKX110、normal boot 和既定序列号，复用 `scripts/read-recovery-ufslog.py` 的 `collect`，只以 `su -c` 包装读取回调。分区几何检查通过，完整 33,554,432 字节保存到 `out/oneplus13t/logs/ufslog-io10-20261117.bin`；手机没有写入。解码命令为 `python3 ../UniXNU-OnePlus13T-reference/tools/gpu-test-loop/read-ufslog.py --from-file out/oneplus13t/logs/ufslog-io10-20261117.bin --no-export --label io10-20261117 --runs out/oneplus13t/logs/decoded`，结果位于 `out/oneplus13t/logs/decoded/20261117-012050-io10-20261117/`。

日志 boot_id `0x1d28227f2`、run_id `0x1e7df7f6`，356 轮、86 个有效槽、0 写入错误，24,736 条记录全部通过 CRC；序号 1–24,771 中缺少 35 条（363、371–404）。最后记录为启动后 1022.950 秒。仅从 UFS 文件解码时，工具因没有另一个 ramoops 来源可比较而给出通用的 freshness unknown；本次记录的运行 ID 不同于 IO9，启动参数对应 IO10，USB 行包含该版新增的 `stable=` 字段。

Wi-Fi 的过程明确复现 IO8 原有故障：38.783 秒进入 mission mode，38.863 秒加载 290,816 字节的 `phy_ucode20.elf`，38.866 秒加载 61,440 字节 AUX。AUX 返回 90、天线切换返回 94 后，CAL_REPORT 在 38.874 秒成功；39.034 秒进入 RDDM，dump 指出 `cmnos_assert_patched.c:604`、`0x1a9046c:0x1a90c80, line#192`。48.873 秒 mode 7 超时（-110）。未见 IO9 的 host DDR 声明或 line 3142 断言，说明撤回消除了该新增阻断，但原有 ELF 传输失败仍在，扫描/BSS/帧计数仍为 0。崩溃时 PCIe AER 的 UE/CE 与 SMMU GFSR 为 0，不能由此证明固件读取的全部内存映射正确。

USB 初次连接为 45.774 秒；确认断开分别在 394.904、753.294、802.495、946.327 秒，前三次随后在 398.678、758.320、807.272 秒重连，断开间隔分别为 3.774、5.026、4.777 秒，最后一次持续到日志结束。用户已确认期间有手动拔插，未给出具体次数和时刻，不能把这四次都归为驱动自发掉线。`rt=1/cable=0/stable=1` 等短暂读数没有立即切换；读取失败也保持已确认状态。stage 14 到断开完成约 9–10 ms，连接完成约 0–2 ms，旧的 4.5 秒通知等待确已消失。三次采样过滤和去掉等待已在本机执行，但不能据此宣布配对正常。

四段 AppleUSBDeviceMux 统计分别为读/写 99/59、38/22、37/23、37/22，各段报告 0 读写错误、0 short packets、0 duplicates。lockdownd（pid 70）启动后，现有跟踪记录 256 对完整 BSD 调用，返回错误码全为 0；512 条上限于 49.298 秒达到，之后不再记录。因此日志没有覆盖稍后爱思配对的详细调用，也没有 Pair 的返回状态或 SpringBoard 通知校验结果。无信任弹窗的根因仍待针对配对阶段取证，sheng 的 fsid 案例目前只是有依据的候选。

下一步应把有限诊断集中到实际配对请求和通知/文件身份检查，并在 Wi-Fi 的 M3/ELF 传输处记录源地址、范围和返回状态，对照上述 piano 的已验证底层流程。不能仅增加一次启动内的普通 syscall 日志总量，也不能直接恢复导致过桌面回归的 statfs 补丁。本轮没有代码改动或新镜像。


<a id="combined-io11"></a>
### IO11：Peach 地址映射候选与配对阶段诊断（2026-11-17）

用户要求继续推进修复，并把手机测试留到明日或之后手动进行。本轮完成代码、主机回归、内核和镜像，不操作手机、不提交或推送。设备与 ABI 仍为 PKX110 / SM8750、iPadOS 17.7.11 / 21H461。

Wi-Fi 对照 [piano 的 WifiSmmuWindow.h，d4a2920](https://github.com/lenzhang/UniXNU-xiaomipad8pro/blob/d4a292050cf8085915854ebeb244c177d7ed6316/package/PianoWifi/WifiSmmuWindow.h)，把原来的 48 MiB 物理池 `0xc0000000..0xc3000000` 映射到设备地址 `0x20000000..0x23000000`。`WifiSmmuWindow.h` 保留来源及许可，使用 4 KiB 页表、2 MiB 块和非缓存页表遍历；在共享 AppsSmmuLock 下仅接管 Wi-Fi 的精确 SID 0x1401，避开其他流占用的 context bank。编程前关闭该 PCIe 端点 bus mastering，确认页表、寄存器及 TLB 同步后才恢复；范围、重叠、重复/掩码流和读回失败均阻止继续启动。原来的物理池、固件、校准策略和其他外设映射保持。

MHI、QMI 和 M3 分配统一使用新的设备地址。M3 请求增加现有 DMA 同步调用及地址/长度记录；HOST_CAP DDR range 继续缺省，与 piano 成功路径一致，未恢复 IO9 的错误声明。原有 line-192 断言与该地址映射差异的因果关系仍是待验证假设。Metal 配置把 `pagani-wifi-log=7` 改为 `15`，开启已有的 RDDM 二进制导出；若再次崩溃，可从既定 UFS 日志导出区取回段表及内存段，继续核对固件传输返回状态。下次解码应保留 export，不能沿用只取文本的 `--no-export`。

USB 保留 IO10 防抖和 FairPlay 启动策略。旧的 512 条普通 BSD 调用额度在启动 49.298 秒耗尽，IO11 改为每 30 秒最多 64 条针对性记录：lockdownd 的固定 XML Request/Error 名称、连接错误，以及 lockdownd/SpringBoard 对 `/System` 和 `/usr/libexec/lockdownd` 查询的卷号。每次读取最多检查 32 KiB，跨内部扫描块保留重叠；只输出固定白名单名称，不输出任意请求内容、证书或配对密钥。二进制 plist 仅记格式标志，跨多次 syscall 的碎片和加密后的内容不作重组或解析。跟踪不改 syscall 参数、返回值、卷号或信任决定。USB 此轮完成诊断缺口修正，尚未形成可验证的 Trust/爱思功能修复；需要下一次实际配对请求确定停点。

验证结果：

- `test-usb-service-trace.py`：固定名称、帧头/扫描边界、复制失败、相关卷号、额度恢复和参数不变检查通过；`test-usb-launch-policy.py`、`test-mobile-services.py`、`test-metal-profile.py` 通过，日志 `/mnt/wsl/unixnu-build/artifacts/logs/wifi-usb-io11-host.log`。
- `CC=clang-21 CXX=clang++-21 ASAN_OPTIONS=detect_leaks=0 python3 Test/check-pagani-wifi-host.py --sm8750-kit ...`：16 个主机测试程序通过，包括 SMMU 窗口、边界/接管/故障路径、UFS/USB 流保留、MHI、RDDM、原生 station/supplicant，以及 WCN7850 + 22 个 Peach 完整栈场景。日志 `/mnt/wsl/unixnu-build/artifacts/logs/wifi-io11-host-final.log`。首次默认 GCC 在未改动的 MHI 测试触发 stringop-overflow 编译诊断；改用生产 Clang 后，旧固件缓存测试在退出时报告未释放缓存。最终关闭 LeakSanitizer 退出检查，ASan 越界及 UBSan 检查保持；未改动这些无关测试或固件缓存逻辑。
- `/mnt/wsl/unixnu-build/workspace/enter-build python3 /mnt/wsl/unixnu-build/workspace/build-guard.py usb-wifi-io11-20261117.log`：完整 ARM64 内核与预链接退出码 0。内核 128,851,968 字节，SHA-256 `48e38bb1486d38eda077247577f8e07add42fad1988063d0c17c5b3c71f34bfe`；实际二进制包含映射、M3、配对记录和 FairPlay 策略标记，缺少 IO9 DDR 声明标记。
- 使用原有打包流程生成 [IO11 boot.img](out/oneplus13t/boot/metal-main-local-io11-20261117/boot.img)，102,182,912 字节，SHA-256 `e180dafb8ac0e95d236b52deeec8a8a0f4e615da283b2000bc970abe4a4f260d`。Run 42 Data/trust、UUID、UEFI/DTB 和 GPU 配置保持配套；FAT 内实际文件、ADT/参数及 Android v4 容器完整读回通过。`boot.json` 和 `packaging.log` 位于同目录。

源码保持在设备基线 `a84204eccb9b183945072e1b9b63de36c8495097` 上的本地改动，归档为 `.ci-inputs/oneplus13t-integrated-sources-20261117-v37.tar.gz`；基线提交本身不包含这些改动。IO10 和更早镜像保留。IO11 尚未临时启动；首轮实测需要确认桌面/UFS、SMMU 新窗口、Wi-Fi 是否越过 ELF 传输断言，以及真实 Pair 的返回状态与信任弹窗。
