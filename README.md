# MMDVM Duplex Hotspot for Raspberry Pi 5

DMR Desk 面向 Raspberry Pi 5 和 BI7JTA 双工板。支持 BrandMeister、双时隙 Caller、无屏首次配置、桌面大字屏和网页管理。当前只做 DMR。

**[开发交接与下一步](docs/CODEX_HANDOFF.md)** · [安装与刷卡](docs/v0.1.0.md) · [Web 更新中心](docs/software-updates.md) · [录音操作与回退](docs/recording-operations.md)

[SIP Lab 3 实验与复测](labs/sip/README.md) 已验证真实手机拨入、分机按键与三秒 DMR 语音回听。可单独启用常驻注册。预设联系人外呼、虚拟手台双向通话和组内应答只在隔离环境验证。真实线路与无线端尚未互通。

## 版本选择

| 用途 | 发布物 | 适用范围 |
| --- | --- | --- |
| 新卡安装 | [v0.1.0 桌面镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0) | 32 GB 或更大 TF 卡，ARM64，Debian 13。旧 Preview 9 / 13 / 14 进入新更新协议需先更换完整镜像 |
| 正式应用 | [v0.1.1](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.1) · Stable | 应用序号 4，首次配置后检查联系人，七英寸字体加粗 |
| 开发应用 | [v0.1.2-dev.10](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.2-dev.10) · Preview | 应用序号 13，更新协议 2。登录后显示共用管理菜单。录音、监控和电源管理需核对独立组件 |

**现役 Pi 5（2026-12-12）** 已热更新 dev.10，仍订阅 Stable。冻结更新器为 dev.5，独立序号 2。设备的原始刷卡版本未确认。现役安装和新卡安装分别验收，详见[核对记录](docs/validation/dev10-baseline.json)。

## 使用与验收

无屏启动可以先接有线网络。系统账户见[刷写说明](docs/v0.1.0.md)，首次在浏览器创建独立的 Web 管理员。`/setup` 引导设置网络、BrandMeister 和电台。电脑用 `/dashboard`，开机全屏用 `/screen`。面板采用[经典灰色主题](docs/classic-theme.md)，支持简体中文和英文。OLED 提供七种配置及防烧屏微移。

- [管理菜单](docs/admin-navigation.md)在登录后提供六个入口，窄屏每行三个。退出后会同步检查其他管理标签页。公共仪表盘保持只读。
- [Netdata](docs/netdata.md) 通过登录保护的本地入口查看。[整机重启](docs/power-management.md)需要空闲检查与二次确认。
- [通话与录音](docs/validation/recording-pi-paired.md)已确认两时隙网络下行、TS2 上行及录音。TS1 繁忙，免做本轮实发。全组呼录音按时隙和方向授权，新装默认关闭。NFS 归档有隔离验收，现役未启用。
- [实机性能](docs/pi5-performance-20261207.md)与[监控、录音、归档的阶段验收](docs/validation/goal-acceptance-status.md)分别记录测试条件。实体七英寸屏与触摸仍待验证。

实验射频AES-256默认关闭、无预置密钥，支持下行及本地重复加密、密钥事务恢复；不提供加密手台上行的反向解密。Motorola XiR E8268i、Hytera G36、AnyTone AT-D878UVII Plus的实际互通仍待现场验证。[配置范围](docs/rf-privacy-admin.md)。

## 目标硬件

| 部件 | 当前记录 |
| --- | --- |
| Raspberry Pi 5 | 实机检测为 4 GB，32 GB TF 卡 |
| BI7JTA 双工板 | 已实测双工链路与板载 OLED，具体 PCB 修订仍待核对 |
| 带风扇的 PoE HAT | 已确认风扇提速与转速反馈；保留官方驱动，PoE 供电与叠装仍需实物核对 |

## 开发资料

- [开发交接](docs/CODEX_HANDOFF.md)索引各阶段研究、源码、验证记录和下一轮验收条件。
- [组件清单](docs/components.md)说明硬件、DMR 核心、构建依赖，以及 MQTT、面板和屏幕的组合关系。
- [DMR 专用构建](docs/dmr-build.md)包含固定版本的构建脚本、DMR 补丁、配置模板、服务文件和验证范围。
- [DMR 开发研究](docs/dmr-development.md)记录 BI7JTA 镜像配置、启动依赖、上游接口差异和 DMR 精简顺序。
- [镜像与上游源码](docs/references.md)列出官方镜像入口、适用场景和上游组件。
- [Pi 5 首次验证](docs/pi5-bring-up.md)介绍供电、板卡、双工和 PoE 叠装的分步验证。
- [镜像构建与复现](docs/rebuild-image.md)
- [功能与验收表](docs/requirements.md)
- [屏幕方案](docs/display-options.md)
- [屏幕大字页与普通面板](docs/display-views.md)
- [远程管理设置](docs/remote-access.md)
- [保留配置的网络升级研究与预检](docs/network-updates.md)
- [homelab备用Cloudflare Tunnel](docs/homelab-cloudflare-backup.md)

<details>
<summary>历史镜像、Preview 版本与早期实测记录</summary>

以下保留各阶段的版本与测试范围。当前发布物见上方版本表。

**[Preview14 完整可刷桌面镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.14-image-dev)。** Raspberry Pi OS ARM64、DMR双工，32GB或更大TF卡；预装Preview14应用和最新配置稳定源的软件包。[下载/刷写说明](docs/preview-14-image.md) · [目标交付及现场事项](docs/preview-14-delivery.md)。

[Preview14应用更新已发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.14-dev)，修复缺少连接日志时误报板卡断线和提前清理Caller；已有Preview13可在 `/settings/updates` 更新。它不是TF镜像，不含内核/系统包或原生核心；[应用更新说明](docs/preview-14.md)。

早期 Preview 设备曾热修[板卡断线检测](docs/validation/modem-runtime-hotfix-live.json)和[Caller 清理](docs/validation/caller-state-hotfix-live.json)。缺少连接日志时显示[通信状态未知](docs/validation/diagnostics-evidence-unknown/README.md)，BrandMeister 认证和板卡收发需分别核验。

Preview14完整镜像的214项实际ARM64应用、31项出厂及188项桌面冷启动/更新链检查通过；297个应用文件匹配正式签名包序号2。压缩1,667,786,856字节、原始12GiB，本地完整解压与GitHub独立重组摘要相同；36项公开附件摘要及35个小附件匿名下载核验通过。[验证记录](docs/validation/preview-14-image/public-release-verification.json)。稳定源刷新至2026-12-08 19:57 UTC，8个D-Bus包更新，1,665包无待升级/held；Pi5内核6.18.65。应用更新另通过正式公钥112项安装流程和214项回归，当时的实际 Pi 公共索引检查使用临时目录、没有生产安装。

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

</details>
