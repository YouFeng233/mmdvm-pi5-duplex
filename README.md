# MMDVM Duplex Hotspot for Raspberry Pi 5

在 Raspberry Pi 5 上搭建 BI7JTA MMDVM 双工热点，当前开发范围为 DMR。记录可复现的硬件配置，并为后续修改主机程序、DMR 网关或 Web 面板做准备。

**正式渠道 [v0.1.1](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.1)** · [v0.1.0 可刷镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0) · [刷写及使用说明](docs/v0.1.0.md) · [Web 更新中心](docs/software-updates.md)。新镜像默认 Stable，旧 Dev / Preview 保留独立渠道；网页支持在线及本地签名软件包、DMR核心更新，以及同一 Debian 大版本内的小版本系统/内核维护。旧 Preview9/13/14 需先刷一次新基线，现机本次未改动。

**历史 [Preview14 完整可刷桌面镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.14-image-dev)。** Raspberry Pi OS ARM64、DMR双工，32GB或更大TF卡；预装Preview14应用和最新配置稳定源的软件包。[下载/刷写说明](docs/preview-14-image.md) · [目标交付及现场事项](docs/preview-14-delivery.md)。

[Preview14应用更新已发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.14-dev)，修复缺少连接日志时误报板卡断线和提前清理Caller；已有Preview13可在 `/settings/updates` 更新。它不是TF镜像，不含内核/系统包或原生核心；[应用更新说明](docs/preview-14.md)。

Preview13/14 提供早期独立应用更新器、签名索引和 `/settings/updates`；v0.1.0 新运行时扩展本地上传、配套原生核心和同大版本系统维护，更新保留设置和Web管理员。保留先前的双工板运行中断连检测、Caller清理和实验核心v4修复，未在现场机器替换原生核心。

**开发版 [v0.1.2-dev.10](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.2-dev.10)** 需要更新运行时 schema 2。管理员登录后，通过[共用管理页头](docs/admin-navigation.md)可直接切换设置、通话记录、录音、监控、更新和电源页面，支持电脑和手机。未登录时隐藏全部六个管理入口。[本地 Netdata](docs/netdata.md) 复用管理员登录，已在 Pi 5 验证 v3 图表时间和字体。[整机重启](docs/power-management.md) 有二次确认和忙时保护。可选录音组件支持双时隙分段、网页回放、容量与保留期策略及可选 NFS 归档。

[配置、启停与回退](docs/recording-operations.md) · [现场验收范围](docs/validation/goal-acceptance-status.md) · [Pi 5 录音开销与转发对照](docs/validation/recording-pi-paired.md)

实验射频AES-256默认关闭、无预置密钥，支持下行及本地重复加密、密钥事务恢复；不提供加密手台上行的反向解密。Motorola XiR E8268i、Hytera G36、AnyTone AT-D878UVII Plus的实际互通仍待现场验证。[配置范围](docs/rf-privacy-admin.md)。

系统账户 `pi-star / raspberry`，已启用SSH，无需显示器创建系统账户；首次浏览器访问单独创建Web管理员。`/settings`独立管理，`/setup`包含手动Wi-Fi地区、BM服务器/密码、频率、板卡检测、OLED、风扇、联系人与国旗。电脑用`/dashboard`，开机屏用`/screen`。保留较粗字体、经典灰色界面、七种OLED配置及尺寸、默认30秒1像素微移、默认关闭的RF ID白名单与简体中文/English。

Preview14完整镜像的214项实际ARM64应用、31项出厂及188项桌面冷启动/更新链检查通过；297个应用文件匹配正式签名包序号2。压缩1,667,786,856字节、原始12GiB，本地完整解压与GitHub独立重组摘要相同；36项公开附件摘要及35个小附件匿名下载核验通过。[验证记录](docs/validation/preview-14-image/public-release-verification.json)。稳定源刷新至2026-12-08 19:57 UTC，8个D-Bus包更新，1,665包无待升级/held；Pi5内核6.18.65。应用更新另通过正式公钥112项安装流程和214项回归，实际Pi公共索引检查使用临时目录、没有生产安装。

现机基于此前9-dev，已热更新双工板运行中断连检测和故障后活动Caller清理；Host/Gateway保持原核心。 后续已热修[缺少诊断证据时的误断线](docs/validation/diagnostics-evidence-unknown/README.md)，当前应报告通信状态未知；BM连接本身不证明射频正常，真实双向语音仍待确认。见[通信检测](docs/validation/modem-runtime-hotfix-live.json)与[Caller状态](docs/validation/caller-state-hotfix-live.json)。上述两项修复已进入[公开Preview12镜像](docs/preview-12.md)，现机未替换原生核心或重刷完整镜像。完整新镜像重刷、BI7JTA发送、实际白名单上行、加密手台互通、部分写入/持续串口故障、物理断电、其他OLED及实体七英寸/触摸仍待现场验证。[性能短测](docs/pi5-performance-20261207.md)已完成并恢复业务。

本次开发增加双时隙 Caller 面板、最近 20 次通话、DMR ID / 姓名 / 登记国家查询、认证后保存配置、NTP / 时区、HDMI / DSI 显示准备，以及可共存的 Tailscale / Cloudflare 远程管理组件。DMR 资料年龄每小时检查一次，满三天后才下载并原子替换。

- [v0.1.0 正式镜像与网页更新](docs/v0.1.0.md)
- [Preview14 完整镜像与目标交付](docs/preview-14-image.md)
- [完整实机验收与只读报告](docs/first-hardware-test.md)
- [新增桌面运行与模拟关机验证](docs/runtime-validation.md)
- [Preview 13 开发预览与更新验证](docs/preview-13.md)
- [Preview 12 开发预览与验证](docs/preview-12.md)
- [Preview 12 现场验收](docs/preview-12-acceptance.md)
- [Preview 11 开发预览与验证](docs/preview-11.md)
- [Preview 11 现场验收](docs/preview-11-acceptance.md)
- [Preview 10 开发预览与验证](docs/preview-10.md)
- [Preview 10 现场验收](docs/preview-10-acceptance.md)
- [Preview 9 使用说明](docs/preview-9.md)
- [Preview 9 目标证据与现场验收](docs/preview-9-acceptance.md)
- [Preview 更新与已知限制](docs/preview-20261203.md)
- [镜像构建与复现](docs/rebuild-image.md)
- [功能与验收表](docs/requirements.md)
- [屏幕方案](docs/display-options.md)
- [源码新增：屏幕大字页与普通面板](docs/display-views.md)
- [远程管理设置](docs/remote-access.md)
- [保留配置的网络升级研究与预检](docs/network-updates.md)
- [homelab备用Cloudflare Tunnel](docs/homelab-cloudflare-backup.md)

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
