# Pi 5 DMR 双工开发研究

研究日期为 2026-12-02，范围为 Raspberry Pi 5、购自 BI7JTA 的双工热点板和 DMR。硬件版本、晶振和实机 modem 标识仍待核对。

## 研究结论

使用 BI7JTA 镜像中的串口与双工设置作为硬件对照，在 Raspberry Pi OS Lite 64 位上构建固定版本的 MMDVM-Host 和 DMRGateway。第一阶段保留 DMRGateway，复现厂商镜像的本机 UDP 链路。

仅关闭其他制式配置仍会留下启动脚本、watchdog、配置页面和更新逻辑中的依赖。精简工作需要覆盖这些入口。当前上游已经改变程序名称、DMR 网络配置键和日志接口，迁移时需同时处理。

## 镜像依据

分析对象为厂商 Drive 目录中的下列文件。前一轮已完整下载、解压并离线读取配置，本轮继续核对公开源码。工作环境重连后此前的临时镜像和报告已不在目录中，因此本轮没有重新执行镜像提取。

```text
J-STAR+RPi5B4B3B_Bookworm_WaylandDesktop_SDRPlusPlusDsd_SvxlinkRef_v3_build20251225_MerryXms_16G-Shirk.rar
压缩包字节数 4351924837
镜像字节数   13486563840
SHA-256      4a8537a1b8597b57df49b0768f229e6507632aac8edd0901378370174bd4c4dd
```

校验值由本次项目分析计算，尚未取得发布者的校验值。文件名中的 Pi 型号属于发布者标注，设备兼容性仍需上机验证。

镜像内部读取结果如下。

| 文件或配置项 | 读取结果 |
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

D-Star、System Fusion、P25、NXDN、M17、FM、POCSAG 的 Host 配置处于关闭状态。镜像仍保留其他网关和跨模式程序的启动链接。

镜像中的旧日志包含不同 modem 的历史标识，其中有 2024 年的测试记录。当前板子的晶振、固件版本和硬件型号需要从实物及现场通信中确认。

镜像和说明文件来自 [厂商下载目录](https://drive.google.com/drive/folders/1H9MXX3Cz0OwgPQ92ZpFnpFLIVNOA1DzP)。[镜像文件](https://drive.google.com/file/d/1MV2tUXf5DZ-IfWuc9D3ysKJBpYmjvw0R/view) · [随镜像说明](https://drive.google.com/file/d/1Lrryyg-fsBV4VwUwKCfGGg5f8k4ylKtj/view)

## DMR 数据链路

```mermaid
flowchart LR
    Radio[DMR 手台] <-->|射频| HAT[BI7JTA 双工板 MCU]
    HAT <-->|GPIO UART 115200| Host[MMDVM-Host]
    Host <-->|本机 UDP 62032 与 62031| Gateway[DMRGateway]
    Gateway <-->|网络协议| Master[选定的 DMR 网络]
```

Host 负责 modem 通信、DMR 收发和时隙控制，Gateway 负责网络连接与规则路由。双工验收需要分别验证 TS1、TS2 及同时使用两个时隙的表现。启用 Duplex 配置或读出固件版本，只完成其中一部分验证。

实际网络、DMR ID、热点后缀、主服务器、频率和网络密码尚未提供，因此目前仅确定本机链路和程序接口。

## 厂商源码入口与耦合

J-STAR 主仓库的子模块记录指向下列源码。分支名称中的 BPiM2 属于仓库命名。本轮核对的是这些公开文件，尚未确认它们与镜像内所有文件的提交版本完全一致。[J-STAR 子模块清单](https://github.com/JTA-STAR/J-STAR/blob/main/.gitmodules)

| 入口 | 行为及精简影响 |
| --- | --- |
| sbin 的 mmdvmhost.service | 启动 /usr/local/bin/MMDVMHost /etc/mmdvmhost，并在启动、重启和停止过程中联动 ircddbgateway。DMR 服务应独立管理。 |
| sbin 的 dmrgateway.service | 检查 Host 的 DMR Network Enable 和 Address 是否符合条件。还用配置是否包含 DMR Network 3 决定是否退回 DMRGateway_old，因此直接缩短配置可能改变所启动的程序。 |
| sbin 的 pistar-watchdog | 根据进程存在与否尝试启动 Host、DMRGateway 和多个其他制式网关。精简时需一起调整其监控范围。 |
| sbin 的 pistar-services | 集中启动、停止多个制式及跨模式服务，配置页面会调用这个入口。 |
| 面板 admin/configure.php | 读取 /etc/mmdvmhost 和 /etc/dmrgateway，生成多个制式的配置，写临时文件后替换，最后调用 pistar-services。Host 临时配置的替换还要求超过 140 行，精简配置前需处理这一条件。 |
| 面板配置与展示 | DMR 页面需要继续读取 Host、Gateway 状态及呼叫信息。迁移到新日志接口后需要适配数据来源。 |

对应源码为 [Host 服务脚本](https://github.com/bi7jta/W0CHP-PiStar-sbin_BPiM2/blob/master/mmdvmhost.service)、[DMR 网关脚本](https://github.com/bi7jta/W0CHP-PiStar-sbin_BPiM2/blob/master/dmrgateway.service)、[watchdog](https://github.com/bi7jta/W0CHP-PiStar-sbin_BPiM2/blob/master/pistar-watchdog)、[服务集合](https://github.com/bi7jta/W0CHP-PiStar-sbin_BPiM2/blob/master/pistar-services)和[配置页面](https://github.com/bi7jta/W0CHP-PiStar-Dash_BPiM2/blob/master/admin/configure.php)。

## 当前上游与镜像的接口差异

| 项目 | 镜像中读取到的接口 | 当前上游接口 |
| --- | --- | --- |
| Host 程序名 | MMDVMHost | Makefile 生成 MMDVM-Host |
| 默认配置 | 由厂商脚本指定 /etc/mmdvmhost | Linux 默认 /etc/MMDVM-Host.ini，也可在命令行指定 |
| UART | 镜像同时保留 Port 和 UARTPort | 使用 Protocol=uart、UARTPort、UARTSpeed |
| DMR 网关地址 | Address | GatewayAddress |
| DMR 网关端口 | Port | GatewayPort |
| Host 本机端口 | Local | LocalPort，另有 LocalAddress |
| 日志 | 厂商面板依赖 Pi-Star 日志生态 | Log.cpp 提供显示输出与 MQTT 发布接口，配置使用 DisplayLevel、MQTTLevel |
| 服务示例 | 厂商 wrapper 配合 Type=forking | 当前上游示例仍写 /usr/local/bin/MMDVMHost，与当前 Makefile 产物不一致，需要修正 |

迁移 DMR Network 时应将旧 Address、Port、Local 映射为 GatewayAddress、GatewayPort、LocalPort，保留本机 UDP 地址和 62031/62032 的对应关系。当前 Conf.cpp 对这些字段按键名匹配，直接沿用旧字段会遗漏所需参数。

新建 systemd 服务时可采用前台运行方案，配置 Daemon=0、Type=simple，ExecStart 显式给出实际二进制和配置路径。配置串口访问权限、工作目录、日志输出和重启策略后再验收。这里记录的是实现方案，尚未部署或验证该服务。

当前 Makefile 使用 C++17、libmosquitto，Host 主程序还包含 nlohmann/json.hpp。构建依赖与 MQTT 运行连接需要一起核对。主程序会尝试建立 MQTT 连接，失败时继续启动后续流程，因此需要单独验收面板的数据通路。

源码依据为 [Host Makefile](https://github.com/g4klx/MMDVM-Host/blob/master/Makefile)、[Host 默认配置](https://github.com/g4klx/MMDVM-Host/blob/master/MMDVM-Host.ini)、[配置解析](https://github.com/g4klx/MMDVM-Host/blob/master/Conf.cpp)、[主程序](https://github.com/g4klx/MMDVM-Host/blob/master/MMDVM-Host.cpp)、[日志接口](https://github.com/g4klx/MMDVM-Host/blob/master/Log.cpp)、[systemd 示例](https://github.com/g4klx/MMDVM-Host/blob/master/linux/systemd/mmdvmhost.service)和[DMRGateway 配置](https://github.com/g4klx/DMRGateway/blob/master/DMRGateway.ini)。

上游 Defines.h 提供 USE_DMR 等制式编译开关。本项目已在固定提交上仅启用 DMR，修复 Modem.cpp 和 P25Trellis.cpp 的条件编译问题，并完成 x86_64 编译与虚拟 modem 启动检查。Makefile 仍通配编译全部 cpp 文件，关闭的制式代码由条件编译处理。ARM64 与实机验证仍待完成。[DMR 专用构建与验证](dmr-build.md) · [制式定义](https://github.com/g4klx/MMDVM-Host/blob/master/Defines.h)

## 精简范围与实施顺序

| 保留或处理对象 | 处理方式 |
| --- | --- |
| MMDVM-Host、DMRGateway | 保留当前 DMR 数据链路，固定来源提交，分别构建和验收。 |
| GPIO UART、网络、SSH、系统时间同步 | 保留并记录设备节点、权限和启动状态。系统时间同步需与 Pi-Star 的 timeserver 程序区别处理。 |
| PHP 面板、nginx、OLED | 按实际交互需求决定。先核对配置写入和状态读取，再精简页面及后台依赖。 |
| 其他制式网关和跨模式转换器 | 从服务集合、watchdog、配置生成、启动链接中移除关联，再处理文件和软件包。 |
| SVXLink、SDR、桌面、VNC 等附加组件 | 在 DMR 功能稳定且管理方式明确后精简，复核软件包反向依赖和启动项。 |
| 板载固件 | 保留当前固件作为硬件对照，取得板型和版本后再研究源码匹配。 |

1. 保存实物型号、接线、UART 实际节点和 modem 返回的版本，完成 GPIO 通信验收。
2. 在备用系统复现 DMRGateway 的本机端口链路，确认网络注册、手台上行、网络下行、TS1/TS2 和 BER。
3. 迁移固定版本的 64 位 Host 与 Gateway，明确配置键、systemd 和日志接口。
4. 调整配置页面、服务集合、watchdog，使保存 DMR 配置后只管理所需服务，并验证重启和断网恢复。
5. 精简其他程序与桌面组件，重启后重复 DMR 验收，再考虑 pi-gen 自动构建。

验收记录应包含两个程序的提交号、配置差异、modem 版本、时隙与 TG、收发结果和异常日志。本文记录源码和既有镜像读数的研究。后续已完成的 x86_64 构建与无射频启动验证见 [DMR 构建记录](dmr-build.md)，ARM64 构建、设备收发和镜像发布仍待实施。

## 本轮源码文件标识

以下为 GitHub contents API 返回的 blob SHA，可用于检查研究所依据的文件内容。

| 文件 | blob SHA |
| --- | --- |
| Host Makefile | 2009208b837f9f68b43b139f6ca33522110997a5 |
| Host 默认配置 | 6f7ce47593363e59f7ef68221208f4f01dd1e0bf |
| Host systemd 示例 | 27ca4ee67c69dc5dc6439320a0ba83810664bb81 |
| Host Defines.h | eec18264081774647586bbf5d30de67241b48a62 |
| 厂商 Host 服务脚本 | 0f8c18c595b1ffcba319f75a765eb798bd0baef9 |
| 厂商 DMR 网关脚本 | f9f1b40460674801eacc6cf1edd4d2012859e48b |
| 厂商 watchdog | 3c2d271b4cde3f0ae0db743b39652264293ea1d2 |
| 厂商服务集合 | 54cca6b4a5fc4fe178c2b8ed683252a2ec254e9a |
