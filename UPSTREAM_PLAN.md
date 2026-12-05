# OnePlus 13T 上游适配计划

本轮在 main 上适配 Metal、SMMU、Turnip、诊断、Wi-Fi、USB、图标服务、触控和灭屏绘制，保持 SM8750 / Adreno830 / iPadOS 17.7.11（21H461）目标。2026-11-07 的 Run 41 已完成全新内核、macOS Metal/Turnip 与 Wi-Fi 服务构建、签名 Data/trust 打包和主机回归，并生成配套测试 `boot.img`。本轮实机验收留待用户手动进行。

## 基线

- 留档分支：[archive，12b4e06](https://github.com/IssacL04/UniXNU-Pagani_SM8750/tree/12b4e06852d65d05e7839c6e0a5c0c16c1252a09)。它保存 Run 36 对应的设备源码、组件引用、v19 源码补丁包及实机记录。
- [Run 36](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/41918525305) 已完成完整内核和 Metal 构建；用户确认桌面启动，反馈应用内滑动明显改善，冷启动和桌面滑动仍会掉帧。“接近 120 帧”是主观反馈，尚无逐帧测量。
- 保留现有固件、256 GB 分区布局、内存窗、CPU 调频和 A830 板级适配。每批修改固定来源提交，以同一套配置和输入构建；archive 保留为回退点。
- 配对内核、Data、trust 和 boot.img 的本地位置见 [STAGE6.md](STAGE6.md)。Git 分支不包含这些二进制产物，也不会延长 Actions 产物保留期限。

## 实施顺序

| 批次 | 适配内容 | 完成条件 |
| --- | --- | --- |
| 0 | 建立本地编译基线，并补齐编码、完成回调、资源释放、线程身份和图标服务的关联诊断；保留日志过滤，线程栈采样只读取状态稳定的等待线程 | 未改功能的基线可重复编译；相同场景能区分 CPU 编码、内存处理、GPU 和显示等待，诊断不引入明显停顿 |
| 1 | Metal 图像内存复用、退役资源后台释放、分配重试前回收及空闲块复用，覆盖上游运行时补丁 0027～0030；编码线程继承 CoreAnimation 渲染线程策略；队列销毁或降级时撤销旧优先级提升 | 内存压力、资源生命周期、编码和队列优先级回归通过；保持 A830 当前单环提交约束，比较冷启动与桌面切换长帧 |
| 2 | ArmSmmu4K 按需分配页表和批量映射叶表遍历优化，同步迁移 A830 调用方及测试夹具 | 映射、解映射、别名检查、分配失败和 TLB 同步回归通过；内核编译及链接通过，再观察映射耗时和页表占用 |
| 3 | Turnip 临时附件、GMEM 内存侧颜色交换、逐线程渲染模式及颜色自检；同步必要的队列优先级接口 | SYSMEM 基线保持可用；GMEM 单独比较颜色、透明度、纹理及帧时间，实机通过后再决定默认渲染路径 |
| 4 | 将新版 mac80211/cfg80211、wpa_supplicant 和连接生命周期接入 PaganiWifi；补齐认证服务、Data 固件、签名与 trust 打包 | 保留 Peach/WCN7880 的供电、PCIe、DMA 和固件适配；按阶段验证启动，再验证扫描、WPA2、DHCP、收发、断线重连及开关 Wi-Fi；接入 21H461 的 Apple80211 通知 ABI |
| 5 | 适配图标服务诊断和按服务设置 launchd 环境的能力；在 21H461 上确认服务入口、渲染选择和缓存行为 | 新装应用、冷启动、桌面、文件夹及重启后的图标完整；比较默认、Metal 和软件渲染的实际结果，按证据选择配置 |
| 6 | 将手势起点、触点身份、短暂丢点处理和抬手事件优化迁移到 S3910 TouchComm/HID 路径，并结合触摸到显示的时间记录检查滑动节奏 | 单指滚动、点按、边缘手势、多指及交叉移动通过；无卡住触点、误释放或手势起点漂移，滤波不得引入可感知延迟 |

每批先完成对应的本地检查，再构建候选镜像并记录设备结果。图标服务沿用原系统服务，不以关闭服务掩盖卡顿；Sheng 的环境变量需要核对 21H461 行为。触控只迁移适用的事件处理逻辑，保留 S3910 协议、坐标和板级参数，不直接替换为 Novatek 驱动。

上游来源固定为本次已抓取快照：UniXNU `13e5973`、AdrenoMetal `e82788d`、ArmSmmu4K `83969cd`、Ath12kWifi `28de7b9`、UniXNU-sheng `4601795`、ShengNovatekTouch `69fdd62`。实现时在提交记录中注明具体移植提交和本地适配。

## 2026-11-07 本地进度

| 批次 | 已完成 | 验证边界 |
| --- | --- | --- |
| 0 | 复用已成功构建的 Run 36 本地基线；迁入线程、编码、完成、资源释放和图标诊断，栈采样限于持锁的稳定等待线程 | 诊断 ABI 和线程状态回归通过；未测量手机长帧 |
| 1 | 迁入运行时补丁 0027～0030、CoreAnimation 编码线程策略继承和队列优先级回收 | 队列优先级回收、macOS 堆别名与复用、重复释放及完成回调 QoS 回归通过；长期内存压力和手机帧时间仍待测量 |
| 2 | ArmSmmu4K 更新到 `83969cd`；A830/GMU 改为按需分配页表，补齐分配失败回滚、调用方和夹具 | 映射、跨 4 GiB 地址、TLB、客户端与生命周期相关回归通过，完整内核通过 |
| 3 | 接入临时附件、GMEM 内存侧颜色交换、逐线程模式和颜色自检；适配本地诊断补丁上下文 | 默认继续使用 `sysmem,nocb`；颜色、透明度及帧时间等待实机比较 |
| 4 | 接入锁定的 mac80211/cfg80211、原版 wpa_supplicant、控制通道、21H461 Apple80211 事件、launchd 缓存合并及签名/trust/Data 接线；保留 Peach 固件与校准路径 | 115 项系统接口检查、主栈完整退出、WPA2/开放网络、重密钥、错误密码与重放拒绝通过；WCN7850 及 Peach 的 6 种校准场景通过 ASan/UBSan。Run 40 已生成并验证新签名包，包含本机两个 ODM 固件文件；硬件开关仍默认关闭，实机连接尚未验证 |
| 5 | 接入图标服务诊断、Data 启用项及按服务设置 launchd 环境的能力，默认保留原系统环境 | launchd 合并与原条目保留测试通过；图标完整性、缓存及渲染选择待实机比较 |
| 6 | S3910 保留控制器触点 ID，首次按下投递失败时保留起点，抬手重试，连续三次读错才释放触点 | S3910/SPI、面板和显示时序综合回归通过；未进行手机触控测试 |

已在锁定源码上验证完整补丁序列：Mesa 18 个补丁、metal2vulkan 30 个补丁均成功应用。

Peach 全栈检查还复现并修复了 MHI 上下文指针丢失 4 字节对齐信息、QMI TLV 整数未对齐访问。共享读写助手新增所有字节偏移的断言。内核构建遇到的私有头文件和加密头文件顺序问题均已修复；每次失败后先清理构建、编译器和临时缓存，再恢复 ABI/签名输入并重建。

本地构建入口为 `/mnt/wsl/unixnu-build/workspace/enter-build`，源码副本位于同卷的 `workspace/run36`。最终命令：

```sh
/mnt/wsl/unixnu-build/workspace/enter-build python3 /mnt/wsl/unixnu-build/workspace/build-guard.py adaptation-final-20261107.log
```

该命令内部执行 `./unixnu kernel -j 6`。完整日志位于 `/mnt/wsl/unixnu-build/artifacts/logs/adaptation-final-20261107.log`，内核位于 `workspace/run36/UniXNU/out/oneplus13t/ipados-17.7.11-21H461/oneplus13t_metal/kernel/kernel.macho`，SHA-256 为 `6a16a4b4140bdd23e067dcd58596dbe1a8326936a33570eca839e15b57c2182e`。最终内核副本及七个仓库的可恢复源码快照已保存到同卷的 `artifacts/adaptation-20261107/kernel.macho` 和 `artifacts/adaptation-20261107/sources.tar.gz`。Run 36 基线另存于同卷的 `artifacts/run36-local-baseline`。

相关回归入口为设备仓的 `scripts/test-stall-stack-patch.py`、`scripts/check-gpu-trace.py`、`scripts/test-wifi-packaging.py --tree <tree>`、`scripts/test-peripherals.py --tree <tree>`，以及组件仓的 `drivers/Adreno830/tests/run-host-tests.py` 和 `drivers/PaganiWifi/Ath12kWifi/tools/test-*.py`、`tools/peach-sim.sh`。测试使用 Clang 和 ASan/UBSan；现有内核模型关闭 LeakSanitizer，主栈退出测试另以分配/释放计数检查生命周期。

构建卷和 VHDX 文件均未达到 80 GB。构建入口监控卷内占用并在超限时终止构建、清理缓存；本轮还单独检查了 `D:\WSL\UniXNU-Build\unixnu-build.vhdx` 的文件大小。本地验证阶段未操作手机。2026-11-07 起继续使用 GitHub Actions 在 macOS 完成 Metal/Turnip、认证服务、签名和 Data/trust 配对构建，再按表中的实机条件验收。

## 2026-11-07 Actions 与测试镜像

[Run 39](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42276555172) 完成新内核的编译、链接、预链接、A830 集成回归和 XNU 补丁检查，随后在 Metal 前端发现诊断安装函数缺少生产调用。修复后，[Run 40](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42281947375) 使用新 runner，复用同源的 Run 39 内核及基础 Data，完成 Metal/Turnip、Wi-Fi 认证服务、签名 Data/trust 和 Metal 主机回归。源码为设备提交 `34c5b41` 与 v23 源码包；固件通过已授权的 Actions Secret 恢复，原文件未进入源码包。

测试镜像位于 `out/oneplus13t/boot/metal-main-40/boot.img`，102,129,664 字节，SHA-256 为 `8260ed42c46af4f909693361f012fbbfc008a072f502e5d7de0a7e1480d6485f`。它使用 Run 40 的配套产物与 Run 36 已测 UEFI/stock DTB；内核/Data UUID、Data 哈希、owner 与原始 Apple trust 模块、FAT 文件和 Android v4 封装回读均通过。详情见 [STAGE6.md](STAGE6.md)。

默认继续使用 `sysmem,nocb` 和 4 GiB 内存窗，图标服务启用，诊断追踪默认关闭。Wi-Fi 新栈、认证服务和 Peach 板级固件已集成，`pagani-wifi` 仍沿用阶段式启用方式，缺省为关闭；先完成基本启动验收，再按驱动文档逐阶段测试 Wi-Fi。主机接口回归沿用 `MVK_CONFIG_USE_MTLHEAP=0`，未验证 MoltenVK 原生 placement-heap 的共享纹理写入路径。2026-11-07 经用户授权执行临时启动，fastboot 的 Sending/Booting 均返回 OKAY，未刷写分区。系统启动、GPU 帧时间、Wi-Fi 连接和 S3910 触控行为仍待实机确认。

最终下载后 D 盘构建卷约使用 22 GiB，VHDX 文件为 31,545,360,384 字节，低于 80 GB 清理阈值。

## Run 40 后续：Wi-Fi、USB、灭屏与桌面排查

用户反馈 Run 40 的桌面卡顿、负一屏和小组件黑白、冷启动白屏，以及灭屏后日志仍可见。桌面截图约 14 FPS、GPU 160 MHz / 68°C，应用内约 89 FPS、GPU 342 MHz。当前 profile 1 在达到 70°C 后限到 160 MHz，低于 60°C 才解除；这与桌面状态相符，但无法单独解释冷启动时的 idle。保留现有温控和 SYSMEM 策略，避免把未经实测的温度阈值或全套启动配置作为修复。

- Wi-Fi：找到确定的配置遗漏，原镜像没有 `pagani-wifi`，驱动直接退出。新候选启用阶段 6，并显式提供 `product/wlan` ADT 节点；保留新版认证服务和本机 Peach 固件。
- USB：移植 [QcomDwc3 e4efe95](https://github.com/UniXNU/QcomDwc3/tree/e4efe95) 的设备模式结构，按 PKX110 的 M31 PHY、PMIH010x repeater、GCC、IRQ 和 SID 重新实现接线。针对原始 21H461 验证 AppleUSBXDCI 的 267 个虚表槽、实例尺寸和字段指令后绑定。候选启用 `pagani-usb=1`，复用系统 USBMux；范围为 USB 2.0 设备模式，主机/OTG 和 USB 3 尚未实现。
- 灭屏：黑帧路径原本保留日志区域，后台状态线程继续绘制。现已全屏清黑、停止休眠期间绘制，亮屏后重画；panic 显示保留。实际渲染器的 ASan/UBSan 检查覆盖黑屏、后台更新、恢复和 panic。
- 桌面：对照 [AdrenoMetal 双平面纹理修复](https://github.com/UniXNU/AdrenoMetal/commit/bcbbc707)、[Adreno740 连续分配退避](https://github.com/UniXNU/Adreno740/commit/01ed692a)，以及 DroidVM 的 [GPU 授权](https://github.com/Droid-VM/UniXNU-droidvm/commit/ede54445)和 [LaunchServices 扩展注册](https://github.com/Droid-VM/UniXNU-droidvm/commit/3bacdc96)案例。当前源码已包含纹理和分配修复，Metal 进程规则实际允许请求设备的所有进程；扩展注册问题仍是待日志验证的假设，尚无证据宣布黑白小组件或冷启动白屏已修复。

配置与 USB 时钟、PHY、复位、SMMU 所有权模型检查通过；首次完整链接发现中断函数名称不匹配，已改用现有 `armcpu_spi_enable/disable`。清缓存后的策略输入恢复现已纳入构建入口。完整本地编译、链接和 USB 原版栈预链接通过，日志为 `/mnt/wsl/unixnu-build/artifacts/logs/wifi-usb-sleep-20261107-retry2.log`，内核 SHA-256 为 `a2dd30c00332094200361fab1f58e0962992e7c5ae51e0ee0450a06c5fa2c2d3`。

[Run 41](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42299358397) 使用设备提交 `38ba795` 和 v24 源码包，完成全新内核、49 项 A830 检查、XNU 补丁检查、Metal/Turnip、Wi-Fi 服务、签名 Data/trust 和 Metal 主机回归。新镜像为 `out/oneplus13t/boot/metal-main-41/boot.img`，102,264,832 字节，SHA-256 `b98238f44254083f1b1601af6ce339b2145acf38e17cc1abdae5d7ec7f09301f`。配套 UUID、Data 内容、trust、内核新增入口、FAT 文件、`pagani-wifi=6 pagani-usb=1`、wlan 节点和 Android v4 封装回读均通过。Run 40 镜像保留。随后于 2026-11-07 21:41 经用户授权执行 Run 41 临时启动，Sending/Booting 均返回 OKAY，总计 3.208 秒，未刷写分区；设备已退出 fastboot，首次电脑检查尚未发现 Apple USB 枚举。用户随后确认已进入桌面、灭屏全黑且亮屏后日志恢复；Wi-Fi 控制中心按钮开启后自动熄灭，设置开关无法开启，USB 仍仅显示充电而无电脑枚举。小组件渲染和冷启动动画问题仍在，用户正在保留该版本静置观察 GPU；目前不能将静置等同于持续编译着色器。详细产物与实机记录见 [STAGE6.md](STAGE6.md)。

## 推送前的本地编译检查

仓库已有 Linux XNU 构建路径，可用于 WSL2 上的真实 ARM64 编译、归档和链接预检。现有入口是主仓的 `scripts/linux/setup-toolchain.py`、`scripts/unixnu/kernel.py` 和各组件构建脚本，无需另建一套编译系统。

2026-11-05 本机检查结果：`setup-toolchain.py --check` 在 `llvm-config missing` 处退出；`/opt/unixnu-linux`、`xcrun`、`cmake` 和 `ninja` 尚未就绪。Android 工具链中的 Clang 可以运行，但不支持 XNU 所需的 `__builtin_xnu_type_summary`，不能直接替代专用工具链。该条是当日的环境记录；2026-11-07 的成功构建已替代这一阻塞。

| 层次 | 本地检查内容 | 能提前发现的故障 |
| --- | --- | --- |
| 源码和配置 | 用将要提交给 CI 的同一个源码包恢复隔离目录，解析 Metal profile，核对组件、同级依赖、补丁应用和生成头文件 | 错误 pin、缺失 AdrenoFirmware 等依赖、补丁冲突、源码目录差异 |
| 快速回归 | 复用相关的 Python、C/C++ 及 ASan/UBSan 检查；保留编译器警告要求，将确实依赖 macOS 的测试单列 | 调用参数遗漏、结构体或函数签名变化、边界错误、纯 Python 导入路径问题 |
| 实际组件编译 | 使用本机 XNU bootstrap 生成的编译记录和真实生成头文件，以 ARM64 Mach-O 目标编译受影响组件、归档，并检查架构和重复强符号 | 缺失声明、真实头文件冲突、生产编译参数问题、重复归档对象；不能以 host fixture 通过代替 |
| 完整内核 | 复用 `./unixnu kernel` 的 bootstrap、组件归档、最终链接和预链接流程；重要接口改动提交前跑一次完整检查 | 跨组件缺失符号、重复定义、归档顺序和预链接问题；bootstrap 为取得编译记录而允许的链接失败不算最终成功 |

后续实施时，在主仓目录先准备并检查工具链：

```sh
python3 scripts/linux/setup-toolchain.py --print-packages
sudo python3 scripts/linux/setup-toolchain.py
python3 scripts/linux/setup-toolchain.py --check
```

安装会编译专用 Clang，并写入工具链前缀及 `/usr/bin` 的兼容工具。完成后再使用与 CI 相同的 Metal 配置、源码包、固件和 ABI 输入建立本地基线；普通默认配置不能代表 Run 36。增量检查复用本地编译记录，不能直接重放带有 macOS 绝对路径的云端命令。

Linux 预检能覆盖大量编译和链接错误，但 Apple Clang、SDK、macOS shell 工具和 Objective-C/Metal 运行时仍有差异。正式 Metal 用户态构建、签名、Data 制作及实际 Metal 主机测试继续在 macOS 完成。若有本地或远程 Mac，可在推送前使用与 Actions 相同的 Xcode/SDK 跑这些检查，进一步缩小差异。

本地预检通过后才提交同一套输入进行云端完整验证。Run 36 本地基线和本轮候选均已通过 Linux 目标内核流程，后续继续以该流程作为提交门槛。

## Run 41 后续：动态频率与温控

用户观察到 342 MHz 时较流畅，降到 160 MHz 后桌面明显卡顿，并要求提高动态频率和各档降频温度。候选保留 profile 1 的启动、纯 bus 投票及失败停止行为，显式 `pagani-gpu-ttarget` 改为选择现有逐档温控。Metal 参数为 `pagani-gpu-maxlevel=9 pagani-gpu-dcvs-min=342 pagani-gpu-ttarget=85`。使用原 DT 频点 342/389/443/525/607/660/734 MHz，ACD 保持关闭。

85°C 以上且温度未下降时每 500 ms 降一档上限，常规温控最低上限为 525 MHz；80°C 以下持续 2 秒后每次恢复一档。105°C 立即限到 389 MHz，低于 100°C 后恢复；传感器持续失效时上限 607 MHz。GPU 正常空闲底频为 342 MHz，触摸和唤醒提升沿用 525 MHz。`test_a830dcvs` 的 873 项 ASan/UBSan 检查与 profile 检查通过，启动参数回归已随 Run 42 的原生 ARM64 驱动检查通过。完整本地 ARM64 内核编译、链接和预链接通过，产物为 128,819,200 字节，SHA-256 `e2bfaf0f18470a0fb90ee9aa5ed32477546705e201b629e31473677d71164d18`，保存在 `/mnt/wsl/unixnu-build/artifacts/gpu-thermal-20261107/`。后续 Run 42 已完成包含 USB/Wi-Fi 诊断的完整云端构建，见下文。

提高频率和温控目标可能增加发热与耗电，仍需实机持续负载验证。Wi-Fi、USB 枚举、小组件和冷启动问题沿用 Run 41 的未解决记录。本轮不重启手机。


## USB / Wi-Fi 可观察性跟进

诊断开发期间，用户将范围收敛为较高 GPU 动态频率及 USB/Wi-Fi，曾暂停小组件处理和新内核构建；后续合并构建已恢复并完成。Run 41 的 USB 无枚举、Wi-Fi 地址 N/A，需要新的初始化证据。BootProgress 增加 WIFI/USB/LOG 三行，驱动记录完成/失败步骤、MAC 发布和电缆/IRQ/控制器状态。RAM 日志加入候选参数，磁盘保存保留 `sheng-log=1` 显式开关；USB 的独立 quiet bit 避免在高风险初始化时继续日志写入。recovery 读取脚本核对本机分区几何，仅导出末尾 32 MiB，解析复用现有工具。

诊断开发阶段的主机回归和三个 ARM64 组件编译已通过；后续完整构建结果见下文。详见 [日志状态及 recovery 命令](STAGE6.md#usb-wifi-logs)。v26 已替换只包含 GPU 候选的 v25，纳入全部日志修改。


### 合并构建已恢复

用户随后要求合并构建，并明确批准推送与 Actions。设备源码 `9528af9` 和 v26 源码包已发布；[Run 42](https://github.com/IssacL04/UniXNU-Pagani_SM8750/actions/runs/42383781767) 通过全新内核编译/链接/预链接、49 项 A830 检查（0 失败、0 跳过）、导入的 XNU 回归、Metal/Turnip/Wi-Fi 构建、签名 Data/trust 和全部 Metal 主机回归。

本地启动镜像为 `out/oneplus13t/boot/metal-main-42/boot.img`，102,273,024 字节，SHA-256 `073a16ce49ababa5b638f49dee09f5018eab1e9a4427c426af316880fd254ec0`。实际内核与云端哈希、Data UUID/完整内容、固件记录、owner/Apple trust、FAT 文件和启动参数、Android v4 封装回读全部通过。持久日志仍关闭；本轮未操作手机，GPU 持续负载与温控、Wi-Fi 连接和 USB 枚举待实机验证。


2026-11-08，用户连接 Fastboot 并要求测试。Run 42 镜像哈希和 `sun`/bootloader 身份核对后，临时 `fastboot boot` 的传输与启动均返回 OKAY，总耗时 3.043 秒，未刷写分区。设备已离开 Fastboot；第一次 Windows 检查未见 Apple/手机 USB 枚举或 USB 错误。用户随后确认 Run 42 已进入桌面；01:18:00 再次检查 Windows，仍未见 Apple/手机 USB 设备或 USB 错误。GPU 调频效果及新诊断行数值待观察，详见 STAGE6.md。


### Run 42 实机停点跟进

2026-11-08 用户截图确认 Wi-Fi 停在 `-202/-3`（S7I 电源状态读取），USB 停在 `-7`（DMA）。USB 使用本机 SMMU 的 36 位地址能力修复错误的 40 位前置条件，并同步 TCR2/页表地址检查。真实 ID 回归先失败、修复后通过。Wi-Fi 的 PPID 与原机 DT 一致，底层错误此前被丢弃；候选增加具体 PMIC 返回码、APID 和原始控制器状态，保留 S7I 读取失败即停止的保护。

用户观察到 GPU 较流畅，App Library/冷启动长帧和小组件仍有问题，本轮依其要求延后。当前截图不能证明进程反复崩溃；Wi-Fi/USB 的功能恢复仍需新内核的实机结果。

本地完整 ARM64 内核和预链接已通过，配对 Run 42 的未变签名 Data/trust，生成 `out/oneplus13t/boot/metal-main-local-io-20261108/boot.img`。实际内容、Data UUID、固件/trust、FAT/ADT/参数和 Android v4 读回通过；源码包为 v27。这次未运行新的 macOS Actions，也未操作手机。下一步需要临时启动该镜像，确认 USB 是否越过 DMA，并读取 Wi-Fi 的具体 PMIC 错误。

用户随后确认 Fastboot 已连接并要求继续测试。01:47:29 的临时启动通过传输和 Booting，总耗时 3.040 秒，未刷写；01:47:54 Windows 未见 Apple/手机 USB 设备或 USB 错误。当前等待新镜像的界面状态和 WIFI/USB 行，尚无功能恢复结论。


第二轮实机读数为 Wi-Fi `-306/-11`（PCIe 未进入 L0）和 USB `-7/d3`（SMMU 规划拒绝）。候选补上 WLAN_EN 前的 RF_CLK1 请求，并在屏幕保留 PCIe debug/PHY/clock 状态及 SMMU 拒绝原因/寄存器值。主机回归通过，保留 S7I、SID 冲突与 bank 占用检查；完整 ARM64 内核/预链接及配对镜像读回通过，第二轮镜像为 `out/oneplus13t/boot/metal-main-local-io2-20261108/boot.img`，源码包 v28，沿用 Run 42 的未变 Data/trust。尚未临时启动；GPU/小组件继续延后。


用户随后确认 Fastboot 已连接。第二轮镜像于 2026-11-08 02:11:06 临时启动，传输和 Booting 均 OKAY，总耗时 3.123 秒，未刷写。启动过渡期短暂出现 bootloader 接口，02:12:03 已消失；Windows 未见 Apple/手机 USB 枚举或 USB 错误。新的 WIFI/USB 诊断和系统界面状态待用户观察。


第二轮用户反馈：Wi-Fi 固定在 `602/0 fw2 net0 irq52`，USB 为 `-7/d3 p6 r814 v80000040 x5`。第三轮候选在控制器停止后合并精确 USB SID 0x40 的重复项，保留其他 stream、旧 bank 和掩码冲突保护；Wi-Fi 等待行显示已有栈日志。旧 USB 实现复现回归失败，修正后 ASan/UBSan 和日志格式回归通过。完整本地 ARM64 内核/预链接及配对镜像读回通过，第三轮镜像为 `out/oneplus13t/boot/metal-main-local-io3-20261108/boot.img`，源码包 v29。沿用 Run 42 Data/trust，尚未实机启动。


用户随后要求继续测试第三轮镜像。2026-11-08 02:26:54 的临时启动传输和 Booting 均 OKAY，总耗时 3.036 秒，未刷写。启动过渡期的 bootloader 接口于 02:27:51 消失，Windows 未见 Apple/手机 USB 设备或 USB 错误。USB 接管结果与 Wi-Fi 日志仍待用户观察。


第三轮实机已越过 USB DMA/发布，读数 `s13 d8 irq0 c1 fs400`；`d8` 来自未初始化的 PM 请求，`fs400` 只是页表格式。第四轮候选按 21H461 精确 ABI 恢复原版传输槽位，改用 gated cable 通知和存在于原版的 standardBringup USBMux 配置。Wi-Fi 报 `failed to start firmware: -5`，位置在 firmware-ready 后的 QMI 配置；候选轮显最近日志全文以读取具体请求失败。主机回归、原版/编译 ABI 检查、完整本地 ARM64 构建及配对镜像读回通过。第四轮镜像为 `out/oneplus13t/boot/metal-main-local-io4-20261108/boot.img`，源码包 v30，沿用未变 Run 42 Data/trust；未操作手机，GPU/小组件继续延后。


用户随后确认 Fastboot 已连接。第四轮镜像于 2026-11-08 02:48:36 临时启动，Sending、Booting 均 OKAY，总耗时 2.943 秒，未刷写。过渡期 bootloader 接口于 02:49:21 消失，Windows 未见 Apple/手机 USB 设备或 USB 错误。等待 USB 新行及 Wi-Fi 最近日志的完整请求错误；尚无功能恢复结论。

第四轮后续读数为 `USB s13 d0 irq1176 on1 dc80600000 ev0 f0`。02:59 和 03:04 的 Windows 检查均识别 `05AC:12AB`，Apple USB Composite Device 与 USB Device 状态为 OK，USB 枚举已通过。本机缺少 Apple Mobile Device 服务及 USBMux 监听，配对和数据服务仍未验证。Wi-Fi 停在 `f2`，日志指向 QMI mode request，但模式编号和错误码待补全；L01-L12 是历史日志轮播。

社区对照确认 QcomDwc3 的独立 SID 一致性映射、Ath12kWifi 的 MHI 固件缓冲区保留与 QMI 按需内存修复均已纳入当前设计或构建输入。sheng 已有 WCN7850 联网实测，Peach 的校准/重启过程仍需本机完整日志判断；OnePlus 13T 参考仓库尚无网络成功验收。引用及证据见 [STAGE6](STAGE6.md#第四轮-usb-枚举与社区对照)。本次未改代码或替换镜像。


完整日志进一步定位到校准 mode 7 期间的固件 system error，后续 INI `-5` 是下游错误，AUX 的 error 90 是状态不兼容。第五轮候选修复现有 RDDM 读取器被零调试掩码屏蔽的问题，屏幕优先显示崩溃记录；校准与微码策略保持。针对性 ASan/UBSan 检查、完整 Linux ARM64 内核/预链接及配对镜像读回均通过；第五份镜像为 `out/oneplus13t/boot/metal-main-local-io5-20261108/boot.img`，源输入 v31，沿用 Run 42 Data/trust。用户确认 Fastboot 就绪后，03:18:29 临时启动获 Sending/Booting OKAY，总计 3.076 秒，无分区刷写。03:19:48 Windows 再次枚举两个状态正常的 05AC:12AB Apple USB 设备；Wi-Fi 崩溃根因仍需新增固件断言。


用户要求把滚动日志保存到存储。当前 Metal profile 启用 `sheng-log=1 pagani-ufslog-ms=3000`；独立镜像 `out/oneplus13t/boot/metal-main-local-io5-ufslog-20261108/boot.img` 复用第五份内核，参数及容器读回、writer 与 recovery reader 检查通过。首次启用前先在 root recovery 备份并核对 `unixnu` 末尾日志区，随后临时启动和采集。实际保存及导出尚未验证；完整 RDDM 二进制导出保持关闭。


TWRP root ADB 已验证分区边界并完整备份 32 MiB 日志区，内容全零；reader 的 Windows adb 多余引号已修正并通过实际读取。03:30:55 按用户确认的流程临时启动落盘镜像，Sending/Booting OKAY，3.069 秒，无分区镜像刷写。下一步回 recovery 导出实际日志并核验 CRC。


落盘日志已在 TWRP 导出：89 轮、0 次写入错误、5,665 条 CRC 有效记录。Peach 在校准请求后进入固件断言；USBMux 已激活，Windows Mobile Device 和爱思服务现已运行。用户要求同时修复 USB/Wi-Fi 并生成新镜像，本轮补全配对身份、SystemOS 根卷 FSID 和临时无密码状态，修正 CALDB 下载长度、按固件能力发送 AUX、校准失败停止，以及已签名 supplicant 的限定启动兼容。11 种栈仿真、KeyStore/服务边界、完整 ARM64 内核/预链接及 FAT/ADT/Android-v4 读回均通过。第六份镜像位于 `out/oneplus13t/boot/metal-main-local-io6-20261108/boot.img`，源码包 v32，配对 Run 42 Data/trust；爱思识别、Trust 和实际联网待实机验证。详见 [记录](STAGE6.md#combined-io6)。


## 第七版 I/O 候选（2026-11-08）

第六版实机进入 SpringBoard 重复 SIGABRT，Wi-Fi 仍触发相同固件断言；USBMux 可发现设备并接受端口连接，但 lockdown 查询超时。第七版撤回破坏卷/文件 ID 一致性的 statfs 改写，补齐 Peach 校准天线请求、修正主机平台标志，并阻止启动失败被后续通知清除。AUX 兼容缩到已观察到的状态 90。USB 日志排除帧号变化，保留连接与故障信息。详细证据与镜像记录见 [STAGE6](STAGE6.md#combined-io7)。本轮不操作手机。

第七份 `metal-main-local-io7-20261108/boot.img` 已通过完整 ARM64 构建和配对容器读回；20 项完整栈模拟及 USB/服务策略检查通过，沿用 Run 42 Data/trust。实际桌面恢复、Trust/爱思与联网待用户醒来后的测试。


## IO7 实机复测（2026-11-16）

临时启动成功，用户确认进入桌面；Wi-Fi 开关仍无法保持开启。USB 最终在 Windows 枚举为状态正常的两个 05AC:12AB Apple 设备，USBMux 能发现本机并连接 62078，但 lockdown QueryType 仍超时。桌面启动恢复，配对和联网尚未恢复。本轮 32 MiB 日志已只读导出，7,688 条 CRC 有效记录、0 次写入错误。Wi-Fi 明确停在天线切换返回 94（NOT_SUPPORTED），在校准前主动退出；原校准断言是否消除尚无证据。USB 日志确认 480 Mbps 和 USBMux 激活，但缺少 lockdownd 请求处理诊断。下一步核对天线请求适用条件，并追踪枚举后的传输和服务响应。详见 [实机记录](STAGE6.md#io7-device-20261116)及[日志诊断](STAGE6.md#io7-log-20261116)。


## IO8：Wi-Fi 兼容修复和上游移植（2026-11-16）

根据 IO7 日志，天线请求返回 NOT_SUPPORTED 时按原厂可选流程继续校准，其他错误保留停止边界。移植 Ath12kWifi `8f34d54` 的缓存元数据优化和 `5f7f5a8` 的接收诊断。USB 保持已枚举的 21H461 栈，加入有上限的 lockdownd BSD 调用日志；QueryType 超时根因仍待下一轮证据。QcomDwc3 新 UCSI 主机角色接口未用于本机设备模式。

23 个完整栈场景、9 组 Wi-Fi 回归、USB/服务检查、完整 ARM64 内核及配对容器读回通过。镜像为 `out/oneplus13t/boot/metal-main-local-io8-20261116/boot.img`，沿用 Run 42 Data/trust 和现有 GPU 配置。源码快照 v34 和 IO7 对照镜像均保留。本轮未操作手机或发布代码。详见 [IO8 记录](STAGE6.md#combined-io8)。


## IO9：同版本 USB 策略和主机内存范围（2026-11-16）

核对 Galaxy Tab S7+ 的 21H461 USB 成功记录及 FairPlay 服务禁用策略、UniXNU-qemu 的 lockdownd MIG 等待记录，并对照 OnePlus CNSS2 的 host DDR 协商。IO9 上报本板实际 DMA 池，补齐 QMI 嵌套编码与回调导出；启动前原子合并 RAM Data 的 FairPlay 禁用项。两项均为针对 IO8 证据的候选，参考仓库没有证明它们能单独解决本机故障。

23 个完整栈场景、USB 策略及现有服务回归、完整 ARM64 构建/预链接、最终回调绑定和配对镜像读回通过。IO9 镜像和源码快照 v35 已保存，Data/trust、UEFI、GPU 配置与 IO8 相同。没有推送代码或启动手机。证据、候选限制和镜像哈希见 [IO9 记录](STAGE6.md#combined-io9)。


IO9 已于 11 月 16 日 23:58 临时启动。17 日 00:01 与 00:02 的两次 USBMux/QueryType 均成功，连续 GetValue 也读回 17.7.11 / 21H461 / iPad7,1；本次启动未再重现旧查询超时。Trust、文件传输和 Wi-Fi 仍待实测，详见 [启动记录](STAGE6.md#io9-device-20261116)。


后续用户实测确认爱思仍超时、没有信任提示、Wi-Fi 无法开启。电脑侧捕获设备暂时消失和 DeviceID 32、37 的重新枚举；连接期间公开属性字典和公钥查询能返回。另有 40 秒只读监听窗口未掉线，尚未确定重枚举触发条件。IO9 目前只改善基础查询路径，USB 稳定性/配对及 Wi-Fi 故障仍未解决，需要本轮手机日志继续定位。


11 月 17 日已只读导出 IO9 日志：23,062 条 CRC 有效记录，八个序号缺失。新增 DDR 范围与固件固定上界检查冲突，造成校准前的新断言；先撤回 bypass 下的声明，再调查 IO8 的 ELF 传输失败。USB 记录 22 次由线缆状态判断触发的断开；后续应处理单次采样即切换，以及日志等待 4.5 秒后使用旧采样的问题，并继续区分真实供电变化与读取异常。lockdownd 跟踪在 45.799 秒达到上限，无法覆盖后来的爱思操作。本轮未改驱动或重建镜像，详见 [IO9 日志分析](STAGE6.md#io9-log-20261117)。


## IO10：按 IO9 日志修正（2026-11-17）

撤回不适用于 bypass 的 DDR 声明及回调；USB 改为连续三次有效采样确认后切换，移除日常线缆通知前的 4.5 秒等待，并区分原始/稳定状态。初始化日志保护、FairPlay 启动策略、GPU 和 Run 42 Data/trust 保持。

USB ASan/UBSan、23 个完整 Wi-Fi 栈场景、ARM64 编译/预链接、实际二进制和完整镜像读回均通过。IO10 镜像及 v36 源码快照已保存；按用户要求暂不测试手机。原有 Wi-Fi ELF 传输失败和 USB 异常读数来源仍需继续定位，详见 [IO10 记录](STAGE6.md#combined-io10)。


用户随后允许测试，IO10 于 11 月 17 日 00:56:22 临时启动，Fastboot 总耗时 3.054 秒、退出码 0。两次独立 USBMux/QueryType 均成功，同一连接的 12 次版本查询在约 55 秒内全部通过；三分钟事件监听中，首次 Attached 后约 152 秒未捕获掉线或重枚举。手机端 Wi-Fi、Trust/爱思与长期稳定性仍待确认，详见 [IO10 实机记录](STAGE6.md#io10-device-20261117)。


## IO11：映射与配对取证（2026-11-17）

IO10 新日志确认原有 ELF 读取断言仍在，用户也确认无 Trust 弹窗、爱思超时。IO11 参考 piano 的 SM8750/Peach 实现，把既有 DMA 物理池映射到 0x20000000 的 stage-1 窗口，记录 M3 地址并开启既有 RDDM 导出。USB 改为可恢复额度的配对请求/错误名和卷号记录；不重启曾导致桌面回归的 statfs-only 修改。

16 个 Wi-Fi 主机测试程序、USB/服务/配置回归、完整 ARM64 内核及镜像读回通过；IO11 镜像和 v37 源码快照保存。按用户要求不操作手机。下一轮手动测试确认新映射是否越过原有断言，并捕获真实 Pair 状态；USB 信任功能尚无可验证修复。详见 [IO11 记录](STAGE6.md#combined-io11)。
