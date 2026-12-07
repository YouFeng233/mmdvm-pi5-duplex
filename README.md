# MMDVM Duplex Hotspot for Raspberry Pi 5

在 Raspberry Pi 5 上搭建 BI7JTA MMDVM 双工热点，当前开发范围为 DMR。记录可复现的硬件配置，并为后续修改主机程序、DMR 网关或 Web 面板做准备。

**现机已热更新 Preview 9 开发版**：完整面板字体更清晰，OLED列表标注常见英寸尺寸，支持七种配置，默认开启30秒1像素防烧屏微移。[说明与验证](docs/preview-9.md)。以下完整下载仍为已验证的 Preview 8。

**已发布 [Preview 8 可刷卡镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.8)。** Raspberry Pi OS 64 位桌面、DMR 双工专用，建议 32 GB 或更大 TF 卡。新增可手动开关的射频 DMR ID 白名单（默认关闭）和简体中文/English；现机已通过 SSH 安装这两项功能。[使用说明](docs/preview-8.md)。

系统账户预设 `pi-star / raspberry`，无需显示器创建系统账户；Web 首次单独创建管理员。`/settings` 独立管理页、四步 `/setup` 向导，手动 Wi-Fi 地区、BM 服务器测速与凭据、频率、板卡检测、OLED 驱动、风扇、联系人和本地国旗。普通浏览器 `/dashboard`，开机屏 `/screen`；灰色稳定面板与本地字体。

Host `b5dc6af`、Gateway `dba831c`，保留旧 HS 设频兼容补丁。本轮从 Preview 7 升级 7 个系统包，核对 1,665 个包，最终待升级与 held 均为 0。Pi 5 内核 `6.18.65+rpt-rpi-2712`；精确版本见发布附件 packages.tsv。

57 项 ARM64 应用、26 项出厂、64 项完整冷启动、31 项 ARM64 Chromium 隔离浏览器及原生 500-ID 白名单检查通过。压缩镜像 1,624,891,732 字节，解压回读一致；24 个公开附件的服务器大小与 SHA256、匿名下载及源码标签均核对。[目标与现场步骤](docs/preview-8-acceptance.md)、[发布核验](docs/validation/preview-8/public-release-verification.json)。

现机已确认板卡初始化、BM 连接、手台下行、OLED 常规信息和风扇；[短时性能测试](docs/pi5-performance-20261207.md)完成后业务已恢复。完整新镜像重刷、白名单手台上行、完整双向语音、实际 Wi-Fi 和未来七英寸实体屏仍待现场验证。可选射频加密[尚未实现，已有参考研究](docs/rf-encryption-research.md)。旧 Release/tag 保持原样。

本次开发增加双时隙 Caller 面板、最近 20 次通话、DMR ID / 姓名 / 登记国家查询、认证后保存配置、NTP / 时区、HDMI / DSI 显示准备，以及可共存的 Tailscale / Cloudflare 远程管理组件。DMR 资料年龄每小时检查一次，满三天后才下载并原子替换。

- [完整实机验收与只读报告](docs/first-hardware-test.md)
- [新增桌面运行与模拟关机验证](docs/runtime-validation.md)
- [Preview 8 使用说明](docs/preview-8.md)
- [Preview 8 目标证据与现场验收](docs/preview-8-acceptance.md)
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
