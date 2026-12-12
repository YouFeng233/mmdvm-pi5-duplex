# DMR 热点组件清单

> 本文保留早期 Lite 方案和依赖研究。已发布的完整镜像采用 Raspberry Pi OS ARM64 桌面版。当前版本与验收边界见[开发交接](CODEX_HANDOFF.md)。

研究日期为 2026-12-02，目标为 Raspberry Pi 5 与购自 BI7JTA 的双工热点板。当前采用 DMR 专用 MMDVM-Host 和 DMRGateway。板型、晶振、屏幕型号和 PoE HAT 型号仍待核实。

## 最小可用组合

硬件由 Pi 5、双工热点板、系统存储、合适的电源、网络连接及匹配的射频附件组成，使用 DMR 手台验收。

软件由 Raspberry Pi OS Lite 64 位、板载现有固件、MMDVM-Host、DMRGateway、运行库和 systemd 服务组成。系统提供网络、DNS、时间同步、日志与 SSH 管理。

核心运行链路如下。

```mermaid
flowchart LR
    Radio[DMR 手台] <-->|射频| HAT[双工板及现有 MCU 固件]
    HAT <-->|UART| Host[MMDVM-Host]
    Host <-->|本机 UDP| Gateway[DMRGateway]
    Gateway <-->|网络| Server[选定的 DMR 服务器]
    Host -->|状态消息| MQTT[可选 MQTT broker]
    Gateway -->|状态消息| MQTT
    MQTT --> Panel[可选 Web 面板后端]
    MQTT --> Display[可选 MMDVM-Display]
    Info[可选 MMDVM-Info] --> MQTT
```

## 硬件

| 组件 | 作用 | 当前处理 |
| --- | --- | --- |
| Raspberry Pi 5 | 运行 Linux、Host 和 Gateway | 已有，内存容量待开机核对 |
| BI7JTA 双工热点板 | 完成 DMR modem 与射频收发 | 已有，需要确认 PCB 版本、MCU、晶振、UART/USB 接口 |
| microSD 与读卡器 | 系统启动、备用卡验证和刷写 | 准备单独的开发卡，容量按所选系统及构建空间确定 |
| Pi 5 兼容 USB-C 电源 | 提供稳定供电 | 首次测试使用独立 USB-C 供电，核对现有电源规格 |
| 散热及安装件 | 控制温度并固定板卡 | 核对散热器、风扇、排针高度和双工板空间 |
| 网络连接 | DMR 服务器接入及维护 | 使用现有以太网或 Wi-Fi |
| 射频附件 | 连接板卡收发接口 | 按实际频段、接口和板卡结构确认天线、馈线或测试负载 |
| DMR 手台 | 验证本地上下行、Color Code 与 TS1/TS2 | 型号及编程配置待确认 |
| PoE HAT 与 PoE 供电端 | 通过网线供电 | 可选，需确认 Pi 5 兼容性及与热点板叠装的电气、结构条件 |
| OLED/Nextion/其他屏幕 | 本机显示状态和呼叫信息 | 可选，型号和连接方式待确认 |

树莓派官方资料列出 Pi 5 可使用合适的 5 V 3 A 电源启动，5 V 5 A USB-PD 电源可提供更充足的外围设备供电预算。实际应同时核算热点板、风扇和其他附件的需求。Pi 5 的官方风扇接口为独立四针连接器，PoE 方案还涉及专用接口与匹配的 HAT。[树莓派供电及硬件文档](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#power-supply)

## 运行软件

| 组件 | 必要程度 | 作用与依据 |
| --- | --- | --- |
| Raspberry Pi OS Lite 64 位 | 当前开发基线 | 提供 ARM64 Linux、设备驱动、软件包及系统服务 |
| 板载 MCU 现有固件 | 必需 | 与 Host 通过 modem 协议通信，具体版本需实机读取 |
| MMDVM-Host | 必需 | 管理 UART modem、DMR 收发、双时隙和本机网络接口 |
| DMRGateway | 当前方案必需 | 延续厂商镜像的本机 UDP 链路，连接所选 DMR 网络并处理路由 |
| libmosquitto 客户端运行库 | 动态链接构建需要 | 两个程序使用的 MQTT 客户端依赖，由发行版软件包解析具体库版本 |
| 标准 C/C++ 运行库 | 必需 | 随系统与软件包依赖提供 |
| systemd | 当前部署方案必需 | 启停、重启、用户权限和 journal 日志 |
| 系统网络、DNS、时间同步 | 网络运行需要 | 使用系统已有服务并核对状态 |
| SSH | 当前开发维护需要 | 远程查看日志、调整配置和维护 |
| Mosquitto broker | MQTT 管理或显示功能需要 | 转发状态、显示和控制消息，通常部署在本机 |
| DMR ID 名称表 | 可选 | 将数字 ID 映射为呼号和名称 |
| MMDVM-Info | 增强面板或显示需要时加入 | 通过 MQTT 提供配置、网络接口、进程及 CPU 状态 |
| MMDVM-Display | 实体屏幕需要时加入 | 接收 MQTT 消息并驱动 OLED、Nextion 等显示设备 |
| Web 服务与面板后端 | 浏览器管理需要时加入 | 提供页面、读取状态、写入配置及执行受控服务操作 |

libmosquitto 客户端库参与程序构建与链接，MQTT broker 是独立进程。此前的 x86_64 检查中，两程序在 broker 未运行时记录连接重试，继续完成虚拟 modem 与本机 UDP 初始化。该结果覆盖了启动检查，面板与屏幕的数据链路还需加入 broker 后验证。[已完成的构建与验证](dmr-build.md) · [Host 构建文件](https://github.com/g4klx/MMDVM-Host/blob/master/Makefile) · [Gateway 构建文件](https://github.com/g4klx/DMRGateway/blob/master/Makefile)

DMR 网络还需要用户的呼号、DMR ID、所选网络的服务器参数和密码，以及与手台一致的频率、Color Code、时隙与 TG 配置。这些属于部署配置，具体网络尚待选择。

## 构建依赖

| 组件或软件包 | 用途 |
| --- | --- |
| Python 3 | 运行仓库构建脚本、记录版本和校验值 |
| Git | 拉取锁定提交、应用补丁并生成版本标识 |
| GNU Make | 执行上游构建规则 |
| C++17 编译器与基础开发工具 | 编译 Host 和 Gateway，Debian 系可通过 build-essential 准备 |
| pkg-config | 获取库的编译与链接参数 |
| libmosquitto-dev | MQTT 客户端头文件和链接信息 |
| nlohmann-json3-dev | JSON 头文件依赖 |

JSON 采用头文件库。编译器、Git 和开发头文件主要用于构建阶段。运行阶段保留实际动态链接依赖，最终列表应在 ARM64 产物上用 ldd 等工具核对。

本项目已提供 [构建脚本](../scripts/build-dmr.py)、[上游版本锁定](../upstream.lock.json)和[DMR 专用补丁](../patches/host-dmr-only.patch)。ARM64 构建仍待验证。

## 显示与 Web 管理的附加组件

当前上游把实体显示功能放到独立的 MMDVM-Display，通过 MQTT 接收 Host 和 MMDVM-Info 的 JSON 数据。OLED 构建还依赖 ArduiPi_OLED，当前 Makefile 使用 USE_OLED 开关并链接相应库。OLED.md 包含旧版构建步骤，Pi 5 驱动兼容性需依据当前代码和实际屏幕验证。[显示驱动说明](https://github.com/g4klx/MMDVM-Display/blob/master/README.md) · [显示构建文件](https://github.com/g4klx/MMDVM-Display/blob/master/Makefile) · [OLED 资料](https://github.com/g4klx/MMDVM-Display/blob/master/OLED.md)

本仓库 Host 模板的 MQTT Name 为 dmr-host。若后续采用 MMDVM-Display，其 HostMQTTName 应匹配 dmr-host。显示配置还需结合 MMDVM-Info 的实例名和配置名对齐。[显示默认配置](https://github.com/g4klx/MMDVM-Display/blob/master/MMDVM-Display.ini) · [MMDVM-Info 说明](https://github.com/g4klx/MMDVM-Info/blob/master/README.md)

浏览器管理有两条可继续研究的路径。

| 路径 | 需要的组件与适配 |
| --- | --- |
| 精简现有 J-STAR 面板 | Web 服务器、PHP-FPM、现有 PHP 页面和系统脚本，需要适配新的配置键、MQTT 数据与 DMR 服务范围 |
| 自建 DMR 面板 | Web 页面、状态与配置后端、MQTT 订阅接口、配置校验及服务控制入口，具体后端技术待选择 |

当前面板研究尚未确定上述路径。仅运行 Host 与 Gateway 的阶段可以通过 SSH 和 journal 验收，浏览器界面随后接入。

## 纳入基线的顺序

1. 核实已有硬件、供电、串口节点和 modem 版本。
2. 准备 Lite 64 位系统、运行库、Host、Gateway、systemd 和 SSH，完成 DMR 核心验收。
3. 加入本机 Mosquitto broker，验证实际状态消息和主题名。
4. 按使用需要加入 Web 面板、ID 名称表、Info 和显示驱动。
5. 核对 PoE HAT 的型号与叠装条件，验证供电方案。

当前主机与热点板已有，是否需要新增硬件取决于现有电源、存储、射频附件和板型核对结果。研究范围中的新增软件尚未部署到用户设备。
