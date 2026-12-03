# MMDVM Duplex Hotspot for Raspberry Pi 5

在 Raspberry Pi 5 上搭建 BI7JTA MMDVM 双工热点，当前开发范围为 DMR。记录可复现的硬件配置，并为后续修改主机程序、DMR 网关或 Web 面板做准备。

**已发布 [Preview 5 可刷卡镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.5)。** 基于官方 Raspberry Pi OS 桌面 ARM64，支持无显示器安装：系统账户预设 `pi-star / raspberry`、私有网络 SSH 开启；接网线启动，在路由器查到 IP 后打开 `http://设备IP/`，首次创建独立 Web 管理员，无需系统账户向导。

Caller 使用深灰表头、灰色内容、蓝色呼号，Source Sans Pro 与 Inconsolata 字体本地内置；只在通话状态和时长小格显示颜色，不整卡闪烁。`/screen` 面向七英寸屏幕并作为桌面开机入口，`/dashboard` 用于普通浏览器。

31 项镜像内 ARM64 测试、18 项出厂检查、41 项完整模拟桌面冷启动检查通过，涵盖真实 SSH 密码登录、Web 首次引导、配置保存、字体、时区及浏览器崩溃恢复；模拟器正常关机。14 个发布附件的服务器大小与 SHA-256 全部核对，匿名下载可用。[烧录与 BI7JTA / BrandMeister 配置](docs/preview-5.md)、[发布核验](docs/validation/preview-5/public-release-verification.json)、[运行验证](docs/runtime-validation.md)。

系统、内核和软件包沿用 Preview 3；Pi 5 原生启动、首次扩容、LightDM、UART / 射频、PoE / 风扇、实体屏与真实远程账户连通仍待实机验收。旧 Release 文件与 tag 保持不变，Preview 4 大色块候选未公开。

本次开发增加双时隙 Caller 面板、最近 20 次通话、DMR ID / 姓名 / 登记国家查询、认证后保存配置、NTP / 时区、HDMI / DSI 显示准备，以及可共存的 Tailscale / Cloudflare 远程管理组件。DMR 资料年龄每小时检查一次，满三天后才下载并原子替换。

- [完整实机验收与只读报告](docs/first-hardware-test.md)
- [新增桌面运行与模拟关机验证](docs/runtime-validation.md)
- [Preview 5 使用说明](docs/preview-5.md)
- [Preview 更新与已知限制](docs/preview-20261203.md)
- [镜像构建与复现](docs/rebuild-image.md)
- [功能与验收表](docs/requirements.md)
- [屏幕方案](docs/display-options.md)
- [源码新增：屏幕大字页与普通面板](docs/display-views.md)
- [远程管理设置](docs/remote-access.md)

## 目标硬件

| 部件 | 当前记录 |
| --- | --- |
| Raspberry Pi 5 | 用户指定 8 GB，32 GB TF 卡 |
| BI7JTA 双工板 | 待核对 PCB 丝印、硬件版本和接口，暂按 GPIO 双工热点 HAT 做资料准备 |
| 带风扇的 PoE HAT | 用户反馈官方纯净系统可直接使用；保留官方默认驱动，供电、风扇及叠装待实机检查 |

## 从这里开始

- [本地 Codex 交接](docs/CODEX_HANDOFF.md)汇总会话背景、已完成结果、操作范围和原始镜像的后续研究任务。
- [组件清单](docs/components.md)说明硬件、DMR 核心、构建依赖，以及 MQTT、面板和屏幕的组合关系。
- [DMR 专用构建](docs/dmr-build.md)包含固定版本的构建脚本、DMR 补丁、配置模板、服务文件和验证范围。
- [DMR 开发研究](docs/dmr-development.md)记录 BI7JTA 镜像配置、启动依赖、上游接口差异和 DMR 精简顺序。
- [镜像与上游源码](docs/references.md)：官方镜像入口、适用场景，以及 Host、面板和板载固件的源码。
- [Pi 5 首次验证](docs/pi5-bring-up.md)：按 USB-C 供电、GPIO modem、双工、PoE 叠装的顺序分步验证，并记录可复现的配置。

**首个里程碑**：只接双工板，使用 USB-C 供电和单独的测试卡，确认 Pi 5 能读取 modem 的固件版本。先保留原有 SD 卡和射频板固件，跑通后再选择要修改的代码层。
