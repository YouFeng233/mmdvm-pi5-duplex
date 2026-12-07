# MMDVM Duplex Hotspot for Raspberry Pi 5

在 Raspberry Pi 5 上搭建 BI7JTA MMDVM 双工热点，当前开发范围为 DMR。记录可复现的硬件配置，并为后续修改主机程序、DMR 网关或 Web 面板做准备。

**Preview 8 开发热更新已安装现机**：新增可手动开关的射频 DMR ID 白名单与中英文界面。57 项应用检查、原生 500-ID 策略检查和 31 项真实浏览器流程通过；白名单默认关闭。[使用与验证范围](docs/preview-8.md)。完整可刷镜像目前仍为 Preview 7。

**已发布 [Preview 7 可刷卡镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.7)。** 64 位 Raspberry Pi OS 桌面、DMR 双工专用，建议 32 GB 或更大的 TF 卡。修复旧 HS 板卡设频兼容与新版 Gateway 的 BrandMeister 上报；系统账户 `pi-star / raspberry`，无需显示器创建系统账户。Web 首次单独创建管理员。

新增 `/settings` 独立管理页与四步 `/setup` 向导：创建管理员、网络与地区、电台与屏幕、完成。Wi-Fi 地区手动选择并显式应用，也可继续有线。包含 BM 服务器测速、密码保存提示、板卡检测、OLED 多驱动、三组风扇配置、联系人更新与本地国旗。`/screen` 开机保持 Caller；普通浏览器使用 `/dashboard`。灰色面板与 Source Sans Pro / Inconsolata 字体沿用原设计。

本轮完整刷新正式软件源，升级 13 个已有软件包、新增 5 个 OLED 依赖，核对 1,665 个已安装包，剩余升级与 held 均为 0。Pi 5 内核保持该次正式源候选 `6.18.65+rpt-rpi-2712`；Chromium 156.0.8078.129、OpenSSL 3.5.10、Mesa 26.2.8、Tailscale 1.106.4、Cloudflared 2026.12.0。Host 锁定 `7283138`，Gateway 锁定 `d75d466`。

50 项镜像内 ARM64 应用测试、26 项出厂检查、53 项完整模拟冷启动检查通过，另通过 16 项实机 Chromium 隔离向导检查。压缩文件解压回读一致，21 个公开附件的服务器大小与 SHA-256 已核对。[安装与版本说明](docs/preview-7.md)、[升级记录](docs/validation/preview-7/upgrade-verification.json)、[发布核验](docs/validation/preview-7/public-release-verification.json)。

此前 Preview 6 加 SSH 热更新已在 Pi 5 确认启动 / 扩容、双工板初始化、BM 连接和风扇提速；OLED 的 I²C-1 `0x3C` 有应答。完整 Preview 7 重刷、手台双向语音、OLED 显示效果、七英寸实体屏及个人远程账户仍待实际验收。参见[目标证据与现场步骤](docs/preview-7-acceptance.md)、[实机热更新记录](docs/live-update-20261207.md)。[Preview 6](docs/preview-6.md)及更早 Release 和 tag 保持原样。

本次开发增加双时隙 Caller 面板、最近 20 次通话、DMR ID / 姓名 / 登记国家查询、认证后保存配置、NTP / 时区、HDMI / DSI 显示准备，以及可共存的 Tailscale / Cloudflare 远程管理组件。DMR 资料年龄每小时检查一次，满三天后才下载并原子替换。

- [完整实机验收与只读报告](docs/first-hardware-test.md)
- [新增桌面运行与模拟关机验证](docs/runtime-validation.md)
- [Preview 7 使用说明](docs/preview-7.md)
- [Preview 7 目标证据与现场验收](docs/preview-7-acceptance.md)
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
| 带风扇的 PoE HAT | 已确认风扇提速与转速反馈；保留官方驱动，PoE 供电与叠装仍需实物核对 |

## 从这里开始

- [本地 Codex 交接](docs/CODEX_HANDOFF.md)汇总会话背景、已完成结果、操作范围和原始镜像的后续研究任务。
- [组件清单](docs/components.md)说明硬件、DMR 核心、构建依赖，以及 MQTT、面板和屏幕的组合关系。
- [DMR 专用构建](docs/dmr-build.md)包含固定版本的构建脚本、DMR 补丁、配置模板、服务文件和验证范围。
- [DMR 开发研究](docs/dmr-development.md)记录 BI7JTA 镜像配置、启动依赖、上游接口差异和 DMR 精简顺序。
- [镜像与上游源码](docs/references.md)：官方镜像入口、适用场景，以及 Host、面板和板载固件的源码。
- [Pi 5 首次验证](docs/pi5-bring-up.md)：按 USB-C 供电、GPIO modem、双工、PoE 叠装的顺序分步验证，并记录可复现的配置。

**当前验收重点**：完整新镜像重刷后复核板卡初始化与 BM 连接，再分别确认 TS1 / TS2 双向语音、OLED 和未来七英寸屏的实际显示。
