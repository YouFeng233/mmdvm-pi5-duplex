# MMDVM Duplex Hotspot for Raspberry Pi 5

在 Raspberry Pi 5 上搭建 BI7JTA MMDVM 双工热点，当前开发范围为 DMR。记录可复现的硬件配置，并为后续修改主机程序、DMR 网关或 Web 面板做准备。

**实机热更新（Preview 7 开发中）**：已修复双工 HS 板设频兼容和新版 Gateway 的 `[Info]` 上报，实机确认板卡初始化与 BrandMeister 连接成功。新增 `/settings` 独立管理页、树莓派侧服务器测速、密码保存提示、CPU / 风扇检测、散热配置、Wi-Fi 管理、手动联系人更新、本地国旗及四种 OLED 驱动选择。[热更新记录与验证范围](docs/live-update-20261207.md)。公开可刷镜像仍为 Preview 6，不包含这次修复。

**已发布 [Preview 6 可刷卡镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.6)。** 已完整刷新官方正式软件源并执行全量升级，1,660 个已安装软件包完成核对，实际更新 19 个，剩余更新与 held 包均为 0。

内核 `6.18.65+rpt-rpi-2712`、通用 ARM64 内核和 raspi-firmware 已是该次查询的官方稳定候选，版本号保持不变。Tailscale 升至 1.106.3、Cloudflared 升至 2026.12.0、Nginx 更新至 Debian 安全修订 deb13u12，并更新树莓派网络、GPIO、EEPROM 与关机工具。两套 DMR 上游提交已核对为当时最新，且在升级后的系统中验证执行。

31 项镜像内 ARM64 测试、18 项出厂检查和 45 项完整模拟冷启动检查通过，使用候选启动分区的内核 / initramfs 验证，模拟器正常关机。16 个发布附件的服务器大小与 SHA-256 全部核对，匿名下载可用。[安装与版本说明](docs/preview-6.md)、[完整升级记录](docs/validation/preview-6/upgrade-verification.json)、[发布核验](docs/validation/preview-6/public-release-verification.json)。

保留 `pi-star / raspberry` 无显示器 SSH、独立 Web 管理员、灰色 Caller、Source Sans Pro / Inconsolata 字体、`/screen` 与 `/dashboard`。Pi 5 原生启动、扩容、UART 双工板初始化、BrandMeister 连接和风扇已完成实机检查；实际手台双向通话、实体 OLED / 七英寸屏及远程账户仍待验收。旧 Release 与 tag 保持不变。

本次开发增加双时隙 Caller 面板、最近 20 次通话、DMR ID / 姓名 / 登记国家查询、认证后保存配置、NTP / 时区、HDMI / DSI 显示准备，以及可共存的 Tailscale / Cloudflare 远程管理组件。DMR 资料年龄每小时检查一次，满三天后才下载并原子替换。

- [完整实机验收与只读报告](docs/first-hardware-test.md)
- [新增桌面运行与模拟关机验证](docs/runtime-validation.md)
- [Preview 6 使用说明](docs/preview-6.md)
- [Preview 更新与已知限制](docs/preview-20261203.md)
- [镜像构建与复现](docs/rebuild-image.md)
- [功能与验收表](docs/requirements.md)
- [屏幕方案](docs/display-options.md)
- [源码新增：屏幕大字页与普通面板](docs/display-views.md)
- [远程管理设置](docs/remote-access.md)

## 目标硬件

| 部件 | 当前记录 |
| --- | --- |
| Raspberry Pi 5 | 实机检测为 4 GB，32 GB TF 卡 |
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
