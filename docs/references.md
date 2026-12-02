# 镜像与上游源码

资料核对日期：2026-12-02。下表的支持范围来自上游说明，并不代表本项目做过实机验证。镜像和固件请从上游下载，本仓库不镜像分发。

## 镜像选择

| 方案 | 在本项目中的用途 |
| --- | --- |
| [WPSD 官方镜像](https://wpsd.radio/#download-wpsd) | Pi 5 的现成热点基线。选择明确列出 Raspberry Pi 5 的镜像。WPSD 手册也将 BI7JTA 列为已知可用的板卡厂商，具体型号仍需实测。参见 [WPSD 安装手册](https://manual.wpsd.radio/install_software/)和[硬件说明](https://manual.wpsd.radio/collect_hardware/)。 |
| [Pi-Star 4 官方镜像](https://www.pistar.uk/downloads/) | 用来对照 BI7JTA 的旧版配置。核对时官方列出 RPi 4.3.7，但下载项未单独给出 Pi 5 兼容说明，不把它当成本项目 Pi 5 的已验证基线。 |
| [Pi-Star OS 公测版](https://www.pistar.uk/beta/) | 官方明确列出支持 Pi 5。它基于 Alpine Linux，使用 A/B 系统分区，需要重新刷卡，并非 Pi-Star 4 的原地升级。适合研究现成系统的镜像构建和升级机制，见[构建仓库](https://github.com/MW0MWZ/Pi-Star_OS)。 |
| [Raspberry Pi OS Lite（64 位）](https://www.raspberrypi.com/software/operating-systems/) | 树莓派端二次开发底座，不预装 MMDVM。先在干净系统上验证 Host，再考虑用 [pi-gen](https://github.com/RPi-Distro/pi-gen) 做自定义镜像。[MW0MWZ 的 Debian 软件包仓库](https://github.com/MW0MWZ/MMDVM_DEB)可作为预编译对照。 |

## 按修改对象找代码

| 修改对象 | 上游入口 |
| --- | --- |
| Pi 上的 modem 通信、模式控制 | [G4KLX/MMDVM-Host](https://github.com/g4klx/MMDVM-Host) |
| DMR 网关和路由 | [G4KLX/DMRGateway](https://github.com/g4klx/DMRGateway) |
| Pi-Star 4 的 PHP 面板 | [AndyTaylorTweet/Pi-Star_DV_Dash](https://github.com/AndyTaylorTweet/Pi-Star_DV_Dash) |
| ADF7021 双工热点板固件 | [MMDVM_HS 上游](https://github.com/juribeparada/MMDVM_HS) · [BI7JTA 固件分支](https://github.com/bi7jta/MMDVM_FW_CA6JAU) · [VR2VYE 固件资料](https://github.com/VR2VYE/MMDVM_HS_firmware) |
| 外接电台的传统 MMDVM 中继板 | [G4KLX/MMDVM 固件](https://github.com/g4klx/MMDVM)；具体板型按厂商文档确认，不与热点板固件混用。 |

后续引入源码时，记录来源仓库和提交号，保留相应的上游许可证与版权声明。切换 Host 或网关版本时，一起记录配置差异，避免直接复用不同发行版的配置文件。

## 硬件参考

- [BI7JTA Wiki（双工热点）](https://wiki.bi7jta.org/wiki/index.php?title=Main_Page#Duplex_HOTSPOT)
- [BI7JTA 双工热点板 GPIO 图](https://wiki.bi7jta.org/wiki/index.php?title=File:Duplex_hotSPOT_GPIO_Definition.jpg)
- [Raspberry Pi 5 产品规格](https://www.raspberrypi.com/products/raspberry-pi-5/)
- [Raspberry Pi 官方 UART 配置](https://www.raspberrypi.com/documentation/computers/configuration.html#configuring-uarts)
- [Raspberry Pi 官方 PoE 接口说明](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#power-over-ethernet-poe-connector)
