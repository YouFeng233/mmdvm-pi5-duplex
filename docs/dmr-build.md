# DMR 专用构建基线

更新日期为 2026-12-02。构建脚本会拉取 upstream.lock.json 固定的源码，为运行脚本的 Linux 架构编译 Host 和 DMRGateway，并输出日志、版本及校验值。

## 已完成验证

- 工作环境为 Debian x86_64，编译器为 GCC 14.2.0。
- scripts/build-dmr.py 已从固定提交重新拉取源码、应用补丁、完成两个程序的编译，并运行 --version。
- 生成的两个程序均为 ELF64 x86-64。Pi 5 的 ARM64 编译和实机测试仍待进行。
- 无射频启动检查将 Host 的 modem 切为 Protocol=null，使用测试 ID 与测试频率，仅打开本机 UDP。Host 与网关持续运行 8 秒并正常响应 SIGTERM。
- Host 日志确认 Null Modem Controller、DMR 协议处理和 62032 端口初始化。网关打开 62031 端口。该检查覆盖配置解析及启动，语音转发和公网注册仍待验证。
- 二进制符号检查确认存在 CDMRControl，未发现其他制式的控制类构造函数。
- systemd-analyze verify 返回 0。验证时将 ExecStart 的二进制路径替换为工作目录内已构建的程序，部署路径和 mmdvm 用户需要在目标机上准备。

本轮测试没有运行 MQTT broker，两个程序记录了连接重试。ID 名称表也未配置，Host 会记录加载提示。后续面板依赖的 MQTT 数据与呼号显示需要单独验收。

## 构建

在 Raspberry Pi OS Lite 64 位上准备 Python 3、Git、GNU Make、C++17 编译器、pkg-config、libmosquitto-dev 和 nlohmann-json3-dev。在仓库根目录执行下列命令。

```bash
python3 scripts/build-dmr.py --jobs 4
```

产物位于 build/dmr，包含 MMDVM-Host、DMRGateway、两个构建日志和 build-result.json。脚本支持 --output 指定目录，并读取 CXX 和 CPPFLAGS。产物包含上游编译时间，SHA-256 会随构建时间和依赖版本变化。它使用本机工具链，当前工作电脑上的 x86-64 产物需要在 Pi 5 上重新构建。

本轮因系统依赖缺失，在工作目录编译了 Mosquitto 2.0.22 的静态客户端库，并使用 nlohmann/json 3.12.0 头文件完成验证。该测试库关闭 TLS 与 SRV。目标机使用发行版的 libmosquitto-dev，相关链接结果需在 ARM64 上复核。

## DMR 专用补丁

patches/host-dmr-only.patch 针对锁定的 Host 提交做了三项修改。

1. Defines.h 只启用 USE_DMR。
2. Modem.cpp 的 setTXInhibit 按相应制式宏保护停止发射与队列清空操作，解决关闭其他制式后的未声明成员错误。
3. P25Trellis.cpp 的实现保护条件与头文件的 USE_P25 条件对齐，解决仅启用 DMR 时类声明缺失的编译错误。

补丁应用检查、DMR 专用完整编译和修改文件的全制式语法检查均已通过。Makefile 仍遍历所有 cpp，关闭的制式代码由条件编译处理。该补丁基于上游代码，其许可沿用相应上游文件的 GPL 条款。

## 配置模板

config/Host.ini.example 和 config/Gateway.ini.example 使用当前上游的配置键。Host 本机端口为 62032，网关本机端口为 62031，地址均为 127.0.0.1。

模板中的身份和频率为待填值。准备 UART 测试前，需要填写呼号、DMR ID、收发频率、Color Code，并核对 modem 的反相、偏移和电平。UARTPort=/dev/ttyAMA0 来自厂商镜像，需结合 Pi 5 的实际设备节点核实。模板中的通用数值参考厂商镜像及上游示例，板级校准仍需实机完成。

Host 的 DMR Network 和 Gateway 的 DMR Network 1 默认关闭。选定网络后，在网关填写服务器地址、端口和密码，并根据该网络的双时隙支持配置路由，再启用两端网络。模板保留 TS1、TS2 的直接转发规则，具体 TG 策略仍待确定。

## 服务文件

deploy/systemd 提供 mmdvm-dmr-host.service 和 mmdvm-dmr-gateway.service，均以前台方式运行并交由 systemd 管理重启。Host 服务会请求启动网关，两个程序的配置须保持 Daemon=0。

部署约定如下。

| 项目 | 路径或设置 |
| --- | --- |
| Host 程序 | /usr/local/bin/MMDVM-Host |
| 网关程序 | /usr/local/bin/DMRGateway |
| Host 配置 | /etc/mmdvm-dmr/Host.ini |
| 网关配置 | /etc/mmdvm-dmr/Gateway.ini |
| 服务用户 | mmdvm，需要预先创建 |
| 串口权限 | Host 服务使用 dialout 附加组，需核对实际设备权限 |
| 状态目录 | systemd 通过 StateDirectory 创建 /var/lib/mmdvm-dmr |
| 运行日志 | systemd journal |

网关密码所在配置文件应仅供 root 与服务用户读取。MQTT 数据供面板使用时，需要准备相应 broker 并验证连接及订阅。服务文件只提供 After=mosquitto.service 的排序，broker 的安装和启用需要在目标系统完成。

这些文件尚未部署到用户设备。当前硬件型号、modem 固件标识和板载晶振仍待核对。首次实机验收继续采用备用卡、USB-C 供电和单块双工板，先验证 modem 通信，再验证 DMR 注册、上下行、TS1/TS2 和射频双工。
