# Pi 5 首次验证

当前自制镜像的操作与验证状态见 [Preview 7 验收范围](preview-7-acceptance.md)。以下保留早期调研阶段的 WPSD / Pi-Star 对照计划。

本页是早期的验证计划。每一步只引入一个变量，方便区分镜像、串口、射频与 PoE 的问题。

## 1. 确认板型，先用 USB-C

- [ ] 核对 Pi 5 的内存容量，记录双工板的 PCB 丝印、版本和接口。
- [ ] 如果是带两个天线口的 GPIO 双工热点 HAT，按下面的热点板流程走。如果是 V3F4 或外接电台的中继板，改按 [BI7JTA 的中继板章节](https://wiki.bi7jta.org/wiki/index.php?title=Main_Page#Repeater_Board)核对，不套用热点板的选项。
- [ ] 保留原卡，用备用卡刷 [WPSD 的 Pi 5 镜像](https://wpsd.radio/#download-wpsd)，并按[官方手册](https://manual.wpsd.radio/install_software/)核对版本和 SHA-256。使用 USB-C 供电，先确认镜像能启动和访问管理界面，再断电安装双工板。此阶段不装 PoE HAT，也不更新射频板固件。

## 2. 验证 Pi 5 能读到 modem

- [ ] 对已确认的 GPIO 双工热点板，优先用 WPSD 的 modem 检测（SSH 下 `sudo wpsd-detectmodem`），核对面板里的设备类型和检测结果；不要误入固件升级菜单。参见 [WPSD 维护手册](https://manual.wpsd.radio/maintenance_items/)。
- [ ] 对照旧版 Pi-Star 时，BI7JTA 对对应 VR2VYE 双工型号推荐 `MMDVM_HS_Hat Dual Hat (VR2VYE) for Pi (GPIO)`。该名称来自 [BI7JTA 的 Pi-Star 文档](https://mmdvm.bi7jta.org/2018/05/mmdvm-uses-experience-and-skills.html)，WPSD 的菜单文案不一定相同。
- [ ] 如果识别失败，先查 GPIO 排针的 TX/RX、所选设备节点及串口控制台占用。Pi 5 的默认主 UART 在独立调试口，不能直接把旧机型的 `/dev/serial0` 或 `/dev/ttyAMA0` 配置当成本机的 GPIO UART；以当前镜像的配置和实际设备为准。参见 [Raspberry Pi 官方 UART 文档](https://www.raspberrypi.com/documentation/computers/configuration.html#configuring-uarts)。

通过条件：Host 日志能读出 modem 固件描述或版本，并且服务重启后仍能识别。记录镜像版本、Host 版本、modem 类型、UART 设备与固件描述。能识别 modem 不代表射频双工已经验证。

## 3. 先验证双工，再加入 PoE

- [ ] 在 USB-C 基线上测试双工收发。记录所用模式、收发频率和可获得的 BER（误码率），保留一份可回退的配置。参见 [BI7JTA 双工热点资料](https://wiki.bi7jta.org/wiki/index.php?title=Main_Page#Duplex_HOTSPOT)。
- [ ] 查清 PoE HAT 型号并核对厂商的 Pi 5 兼容说明。官方[旧款 PoE+ HAT](https://www.raspberrypi.com/products/poe-plus-hat/)只列出 Pi 4 和 3B+，Pi 5 的 PoE 排针位置有变化。对照 [Pi 5 官方说明](https://www.raspberrypi.com/news/introducing-raspberry-pi-5/)核对接头位置。
- [ ] 只有在厂商资料确认兼容后，才试装两块板。核对 GPIO 是否能穿透、UART 和其他引脚是否冲突，以及铜柱高度、风扇间隙、风道和天线接头空间。PoE 测试时，复查冷启动、风扇、温度、modem 识别及收发误码表现，并与 USB-C 基线对比。

## 实测记录模板

| 项目 | 记录 |
| --- | --- |
| 日期、Pi 5 内存 | 待填 |
| 镜像文件名与 SHA-256 | 待填 |
| BI7JTA 板型 / PCB 版本、固件描述 | 待填 |
| Host 版本、modem 类型、UART 设备 | 待填 |
| 双工模式、收发与 BER | 待填 |
| PoE HAT 型号、叠装与散热结果 | 待填 |
| 未通过项与复现步骤 | 待填 |
