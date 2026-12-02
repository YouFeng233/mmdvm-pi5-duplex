# Raspberry Pi 5 DMR 双工热点项目交接

整理日期为 2026-12-02。用于将现有云端会话迁移到用户的本地 Codex 项目。

## 给接手 Codex 的首要说明

用户正在研究购自 BI7JTA 的 MMDVM 双工热点板，希望在 Raspberry Pi 5 上进行二次开发，已明确只使用 DMR。

当前优先任务为在本地继续深入分析 BI7JTA 原始系统镜像，查清软件组成、启动链路、厂商修改和精简依赖。用户希望利用本地大文件分析能力，解决云端上传及临时文件保留的问题。

先核对仓库现状、当地文件路径和工具环境。已有研究及构建记录提供了线索，镜像全量审计和 Pi 5 实机验证尚待完成。

## 仓库与交接范围

项目仓库为 https://github.com/YouFeng233/mmdvm-pi5-duplex ，当前工作分支为 main。

仓库已有研究文档、构建脚本、DMR 专用补丁、配置模板和服务文件。用户已允许将项目文件存放到这个已有仓库。

本文件是对既有对话和交付物的项目摘要，内容聚焦技术事实、用户要求、已完成验证和待办事项。

## 用户明确要求

- 交流和研究文档使用中文。
- 硬件为 Raspberry Pi 5 与从 BI7JTA 购买的双工热点板。
- 开发范围为 DMR，其他数字制式及无关功能可研究精简。
- 板型、丝印、晶振、MCU 和实际连接方式尚未确认，暂按可能的 GPIO UART HAT 研究。
- 先不要刷写 HAT/MCU 固件。
- 先不要修改用户实际设备。
- 先不要创建新的外部仓库，继续使用已经提供的项目仓库。
- 除已确定的 DMR 范围，具体修改面板、Host、Gateway 或 MCU 的功能目标尚未选定。
- 本地镜像分析、源码研究和隔离构建可以继续推进，实机操作沿用上述范围限制。

## 已知硬件

| 项目 | 现状 |
| --- | --- |
| Raspberry Pi 5 | 已有，README 记载据记忆为 8 GB，需开机核对 |
| BI7JTA 双工热点板 | 已有，卖家来源确认，具体 PCB 版本和器件未确认 |
| 带风扇 PoE HAT | README 已记录，型号、Pi 5 兼容性和叠装条件未确认 |
| 显示屏 | 型号及是否需要保留未确认 |
| 电源、系统卡、射频附件 | 具体规格未核对 |
| DMR 手台 | 型号及编程配置未提供 |

Pi 5 的 40 针 GPIO14/15 UART 与独立调试串口需要分别核对。实际 HAT 端口应结合设备树、设备节点和接线确认。早期讨论提到 uart0-pi5 overlay，厂商镜像读取到的实际设置见后文。

## Windows 本地项目安排

用户此前使用“资源管理器”表述本地文件操作。下面采用 Windows 目录举例，实际系统和路径需要在接手时确认。

建议将代码和大镜像分别存放，示例目录如下。

```text
D:\Projects\mmdvm-pi5-duplex\
D:\MMDVM-images\BI7JTA\
```

代码仓库可在本地选择的父目录下克隆。

```powershell
git clone https://github.com/YouFeng233/mmdvm-pi5-duplex.git
cd mmdvm-pi5-duplex
```

将克隆后的目录作为本地 Codex 项目，并让它读取本文件。随后提供镜像压缩包的实际绝对路径，Codex 即可据本地可用工具继续分析。

镜像解压后约为 13.49 GB，压缩包约为 4.35 GB，分析时需同时考虑原文件、解压产物和临时空间。

现有构建脚本面向 Linux。接手时应核对本地是否有合适的 Linux 构建环境，Pi 5 的原生 ARM64 构建另行验收。

仓库用于代码、脱敏配置和分析记录，大镜像放在仓库外的本地目录中。

## 厂商镜像

厂商项目为 J-STAR。

- 项目入口为 https://github.com/JTA-STAR/J-STAR
- 下载目录为 https://drive.google.com/drive/folders/1H9MXX3Cz0OwgPQ92ZpFnpFLIVNOA1DzP
- 镜像文件为 https://drive.google.com/file/d/1MV2tUXf5DZ-IfWuc9D3ysKJBpYmjvw0R/view
- 随附说明为 https://drive.google.com/file/d/1Lrryyg-fsBV4VwUwKCfGGg5f8k4ylKtj/view

已分析压缩包的文件名如下。

```text
J-STAR+RPi5B4B3B_Bookworm_WaylandDesktop_SDRPlusPlusDsd_SvxlinkRef_v3_build20251225_MerryXms_16G-Shirk.rar
```

随附说明标注版本为 v3_build20251225_MerryXms，包内镜像为相同主体名称的 .img 文件。

| 项目 | 记录 |
| --- | --- |
| 压缩包字节数 | 4351924837 |
| 镜像字节数 | 13486563840 |
| 压缩包 SHA-256 | 4a8537a1b8597b57df49b0768f229e6507632aac8edd0901378370174bd4c4dd |

SHA-256 来自此前下载后计算，尚未取得发布者校验值。本地应重新计算并比对，以确认接续分析的是同一个文件。

早期 GitHub README 的 Pi 5 Lite Preview 说明，与这个较新的下载文件存在版本差异。镜像实际内容应结合随附说明和本地提取结果判断。

## 云端工作环境情况

曾使用一台独立的 Linux 云端工作电脑，路径为 /workspace/scratch/4c74bf6e120a。它与用户的 Windows 电脑及树莓派各自独立。

Google Drive 工具能够读取文件清单和说明，但获取压缩包时返回单文件 268435456 字节上限。随后曾通过公开下载入口完整获取压缩包并解压。

当时使用 Python 的 libarchive-c、pyfatfs 和 dissect.extfs 读取镜像，没有启动镜像系统。

工作环境重新连接后，先前下载的镜像、工具和临时报告已不在目录中。后续研究沿用了会话中的提取结果，并将研究文档、构建代码及验证摘要保存到 GitHub。接手时应从本地文件重新建立可复核证据。

此前给用户的云端绝对路径不能在用户的 Windows 资源管理器中直接使用。本地项目使用用户实际选定的目录。

## 已从镜像读取的配置

以下是此前直接从镜像提取的记录，本地可按路径复核。

| 文件或参数 | 读取结果 |
| --- | --- |
| /usr/lib/os-release | Raspbian GNU/Linux 12 Bookworm |
| /usr/local/bin/MMDVMHost | ELF32、ARM |
| 启动分区 config.txt | enable_uart=1、dtoverlay=disable-bt、dtparam=uart0=on |
| 启动分区 cmdline.txt | console=tty1，没有指定串口控制台 |
| /etc/mmdvmhost 的 General | Duplex=1、Display=OLED |
| Modem | Protocol=uart、Port=/dev/ttyAMA0、UARTPort=/dev/ttyAMA0、UARTSpeed=115200 |
| DMR | Enable=1、ColorCode=1 |
| DMR Network | Enable=1、Address=127.0.0.1、Port=62031、Local=62032 |
| /etc/dmrgateway 的 General | LocalAddress=127.0.0.1、LocalPort=62031、RptAddress=127.0.0.1、RptPort=62032 |
| mmdvmhost.timer | OnStartupSec=30 |

镜像 Host 中 D-Star、System Fusion、P25、NXDN、M17、FM、POCSAG 等配置为关闭状态，但存在多个额外网关和跨模式程序的服务启动链接。启动链接只能证明配置状态，运行情况还取决于脚本条件。

镜像保留了 2024 年的历史日志，出现过多种 modem 标识。用户实物的晶振和固件版本仍需另行确认。

## 厂商脚本和面板的研究发现

J-STAR 的 .gitmodules 指向 BI7JTA 的下列公开仓库。

- 面板 https://github.com/bi7jta/W0CHP-PiStar-Dash_BPiM2
- 系统脚本 https://github.com/bi7jta/W0CHP-PiStar-sbin_BPiM2
- 定制源码 https://github.com/bi7jta/W0CHP-CustomBinaries-Source_BPiM2

这些源码与镜像内全部文件的提交对应关系尚未逐项确认。

已发现的耦合如下。

1. mmdvmhost.service 包装脚本在 Host 启停过程中联动 ircddbgateway。
2. dmrgateway.service 检查旧式 Host 配置，且根据配置是否包含 DMR Network 3 决定是否使用 DMRGateway_old。直接精简配置段可能影响实际启动程序。
3. pistar-watchdog 会尝试启动多个制式的网关及跨模式程序。
4. pistar-services 集中启停大量服务，面板保存配置后调用它。
5. admin/configure.php 生成多个制式配置，临时 Host 配置替换还有超过 140 行的条件。
6. 面板、服务、watchdog、更新和恢复配置需要一起追踪，单独调整 Host 的 Enable 字段只能覆盖一部分精简工作。

## 已建立的源码开发基线

最初讨论过 WPSD 镜像作为硬件对照，以及 Raspberry Pi OS Lite 64 位加上游源码作为可维护底座。后来依据用户的厂商来源，优先研究 BI7JTA J-STAR 镜像。

现有源码基线采用以下版本，以仓库 upstream.lock.json 为准。

| 程序 | 仓库 | 固定提交 |
| --- | --- | --- |
| MMDVM-Host | https://github.com/g4klx/MMDVM-Host | 348d65ac138162287d5987a1c2d2d09be1cb081b |
| DMRGateway | https://github.com/g4klx/DMRGateway | d75d466c4bb4168a67ea6b36b006a05865b87f97 |

现有程序链路为 DMR 手台、板载 modem、MMDVM-Host、本机 UDP、DMRGateway、所选 DMR 网络。

上游接口与镜像的差异如下。

| 项目 | 厂商镜像接口 | 锁定上游接口 |
| --- | --- | --- |
| Host 程序名 | MMDVMHost | MMDVM-Host |
| Host 配置 | /etc/mmdvmhost | 默认 /etc/MMDVM-Host.ini，可显式指定 |
| UART | 同时保留 Port 与 UARTPort | Protocol、UARTPort、UARTSpeed |
| 网关地址键 | Address | GatewayAddress |
| 网关端口键 | Port | GatewayPort |
| Host 本机端口键 | Local | LocalPort，另有 LocalAddress |
| 日志和显示 | Pi-Star 生态接口 | 显示输出、MQTT，实体显示另有独立程序 |

研究时还发现上游 systemd 示例保留了旧可执行文件名，仓库已提供独立的服务模板。

## DMR 专用补丁及验证

patches/host-dmr-only.patch 做了三项调整。

1. Defines.h 只启用 USE_DMR。
2. Modem.cpp 的 setTXInhibit 按对应制式宏保护队列成员和相关调用，修复其他制式关闭后的未声明成员编译错误。
3. P25Trellis.cpp 的实现保护条件与头文件 USE_P25 对齐，修复仅启用 DMR 时缺失类声明的问题。

已完成的验证范围如下。

- Debian x86_64、GCC 14.2.0 环境下的完整构建。
- 构建脚本重新拉取固定提交、应用补丁、编译两个程序和执行版本查询。
- 两个程序均生成 ELF64 x86-64 产物。
- Host 中可见 DMR 控制类，未发现其他制式控制类构造函数。
- 修改源文件的全制式语法检查。
- 使用 Protocol=null 的虚拟 modem 和本机 UDP，两个进程持续运行 8 秒后正常响应 SIGTERM。
- Host 初始化本机端口 62032，Gateway 初始化 62031。
- systemd-analyze verify 返回 0，检查时将二进制路径替换为已构建的本地路径。

测试使用本地静态编译的 Mosquitto 2.0.22 客户端库与 nlohmann/json 3.12.0 头文件。测试库关闭了 TLS 与 SRV。目标 Pi 5 使用发行版库时还需复核。

测试期间 MQTT broker 和 ID 名称表尚未配置，记录了连接重试及名称表加载提示。

ARM64 编译、真实 UART、真实板卡、DMR 服务器注册、语音上下行、双时隙同时使用、BER 和射频双工均未完成验证。

源码构建的结果属于独立开发基线。BI7JTA 原始镜像的完整审计、精简和启动验收仍在后续任务中。

## 已保存的仓库文件

| 路径 | 用途 |
| --- | --- |
| README.md | 目标、状态和文档入口 |
| docs/references.md | 镜像、固件、Host 和面板来源 |
| docs/pi5-bring-up.md | 分阶段硬件验收步骤 |
| docs/dmr-development.md | 厂商镜像配置与迁移研究 |
| docs/dmr-build.md | 构建方法和验证范围 |
| docs/dmr-build-result.json | 此前 x86_64 产物版本和校验值 |
| docs/dmr-validation.json | 此前无射频验证结果 |
| docs/components.md | 硬件、运行、构建、面板与显示组件清单 |
| upstream.lock.json | 上游提交锁定 |
| scripts/build-dmr.py | Linux 本机构建脚本 |
| patches/host-dmr-only.patch | DMR 专用补丁 |
| config/Host.ini.example | Host 配置模板 |
| config/Gateway.ini.example | Gateway 配置模板 |
| deploy/systemd/mmdvm-dmr-host.service | 前台 Host 服务模板 |
| deploy/systemd/mmdvm-dmr-gateway.service | 前台网关服务模板 |

模板中的呼号、ID、频率、服务器和密码待填写，网络默认关闭。服务用户和目标机路径也需要准备。

本地克隆后以仓库实际内容为准，重新验证生成文件。历史校验值记录对应当时构建，上游包含编译时间，重新构建的二进制 SHA-256 可能变化。

## 组件研究结论

DMR 核心需要 Linux 系统、现有板载固件、Host、Gateway、运行库及系统服务。客户端 libmosquitto 参与链接，broker 负责独立的消息转发。

加入管理或显示功能时，再研究以下组件。

- Mosquitto broker，承接 MQTT 状态及显示消息。
- MMDVM-Info，提供配置、网卡、进程和 CPU 状态。
- MMDVM-Display，驱动屏幕，OLED 需要额外显示库及 Pi 5 适配验证。
- Web 服务和后端，提供页面、配置校验和服务管理。
- DMR ID 名称表，提供呼号及名称显示。

MMDVM-Display 的 HostMQTTName 需要匹配本仓库 Host 模板中的 dmr-host。

面板可研究精简 J-STAR 或自建 DMR 面板，用户尚未选定路线。屏幕和 PoE 的需求及具体硬件也未确认。

## 镜像尚未研究完成的内容

用户曾明确询问“镜像研究透了吗”，前序助手已确认尚未完成全面研究，并纠正此前表述。

后续需要核对以下项目。

1. 全部已安装软件包、CPU 架构、内核、启动文件和分区。
2. 全部服务、timer、cron、开机脚本及配置触发条件。
3. 网络、AP、DNS、时间、日志和文件系统读写策略。
4. 镜像内 Git 元数据、二进制版本、源码对应关系和厂商修改。
5. 面板保存配置、恢复出厂、备份恢复和自动更新的完整调用链。
6. OLED、Nextion、GPIO、UART 权限和板卡复位依赖。
7. 其他制式、跨模式、SVXLink、SDR、桌面和远程桌面组件的依赖。
8. DMR 精简方案及回退方式。
9. 镜像精简后的启动、网络恢复及目标硬件验收。

## 本地继续工作的顺序

1. 读取本交接文件和当前仓库，确认本地镜像路径及可用空间。
2. 计算原始压缩包 SHA-256，对照本文件记录，提取随附说明及分区结构。
3. 使用本地工具读取镜像文件，保存软件包、服务、定时任务和关键配置的清单。
4. 追踪关键启动、面板写入、更新与恢复入口，记录文件路径、代码依据和版本。
5. 将每项拟精简组件的服务、程序、配置、调用者及包依赖对应起来，形成可审核方案。
6. 根据核查结果更新仓库文档和开发基线，再确定是否制作精简系统。
7. ARM64 构建和硬件验收结合用户实际设备条件推进。

静态分析阶段着重读取文件和源码。原始镜像保留为后续对照，试验修改使用副本或可追踪的构建输出。用户设备及板载固件的操作范围沿用本文件中的明确要求。

## 可交给新 Codex 的启动任务

```text
请先阅读 docs/CODEX_HANDOFF.md、README.md 和 docs/dmr-development.md，
然后检查当前仓库与本地工具环境。

继续研究 BI7JTA J-STAR 原始镜像，优先建立完整的软件包、服务、
timer/cron、面板配置写入、自动更新和恢复配置的依赖清单，
为 Raspberry Pi 5 的 DMR 专用开发与精简提供依据。

镜像绝对路径由我提供。请先计算文件校验值并核对版本。
研究结论保存到现有仓库的文档中，引用具体路径和代码依据。
沿用会话中的设备与固件操作限制。
```

## 2026-12-03 后续进展

用户明确要求开发更新及时推送到现有 GitHub 仓库，即使是 preview 版本也可以。已推送 ARM64 桌面镜像源码与 `v0.1.0-preview.1` 标签；后续按可验证的里程碑继续同步。当前软件证据与未完成项以 README、preview 文档和 docs/validation 下的实际记录为准。不要将这些检查误写为 Pi 5 / BI7JTA 实机验收通过。
