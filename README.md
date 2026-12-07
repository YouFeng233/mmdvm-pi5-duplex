# MMDVM Duplex Hotspot for Raspberry Pi 5

在 Raspberry Pi 5 上搭建 BI7JTA MMDVM 双工热点，当前开发范围为 DMR。记录可复现的硬件配置，并为后续修改主机程序、DMR 网关或 Web 面板做准备。

**已发布 [Preview 9 完整可刷镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.9)。** Raspberry Pi OS 64位桌面、DMR双工专用，建议32GB或更大TF卡。加入完整面板更清晰的字体、OLED英寸尺寸与七种配置、默认开启的30秒1像素微移；保留默认关闭的RF DMR ID白名单与简体中文/English。[本版说明](docs/preview-9.md)。

系统账户 `pi-star / raspberry`，已启用SSH，无需显示器创建系统账户；Web首次单独创建管理员。`/settings`独立管理，四步`/setup`包含手动Wi-Fi地区、BM服务器/密码、频率、板卡检测、OLED、风扇、联系人与国旗。电脑用`/dashboard`，开机屏用`/screen`，灰色主体不闪烁。

Host `e7757d2`、Gateway `dba831c`，保留旧HS设频兼容和DMR-only构建。系统源完整复查1,665包，待升级/held为0；Pi5内核6.18.65+rpt-rpi-2712。OLED独立环境固定luma.oled 3.16.0/core 2.6.0，wheel与许可证随源码提供；精确系统版本见packages.tsv。

60项镜像内ARM64应用、28项出厂、73项完整冷启动、11项实机ARM64 Chromium隔离界面、原生500-ID策略检查通过。压缩1,629,687,172字节、原始12GiB；解压回读一致，25项公开附件大小/SHA256、匿名下载与源码标签已核对。[现场步骤与范围](docs/preview-9-acceptance.md)、[发布核验](docs/validation/preview-9/public-release-verification.json)。

现机保持9-dev热更新版本，已验证新字体、SH1106数据发送、微移phase变化、BM连接且收发未重启；用户此前确认手台下行和OLED信息。完整Preview9重刷、手台白名单上行/双向、实际Wi-Fi、其他OLED实物和七英寸/触摸仍待现场核对。[性能短测](docs/pi5-performance-20261207.md)已完成并恢复业务；[可选RF语音加密尚未实现](docs/rf-encryption-research.md)。旧Release/tag保持原样。

本次开发增加双时隙 Caller 面板、最近 20 次通话、DMR ID / 姓名 / 登记国家查询、认证后保存配置、NTP / 时区、HDMI / DSI 显示准备，以及可共存的 Tailscale / Cloudflare 远程管理组件。DMR 资料年龄每小时检查一次，满三天后才下载并原子替换。

- [完整实机验收与只读报告](docs/first-hardware-test.md)
- [新增桌面运行与模拟关机验证](docs/runtime-validation.md)
- [Preview 9 使用说明](docs/preview-9.md)
- [Preview 9 目标证据与现场验收](docs/preview-9-acceptance.md)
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
