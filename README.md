# MMDVM Duplex Hotspot for Raspberry Pi 5

在 Raspberry Pi 5 上搭建 BI7JTA MMDVM 双工热点，当前开发范围为 DMR。记录可复现的硬件配置，并为后续修改主机程序、DMR 网关或 Web 面板做准备。

**已发布 [Preview 10 development 完整可刷镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.10-dev)。** Raspberry Pi OS 64位桌面、DMR双工专用，建议32GB或更大TF卡。[本版说明](docs/preview-10.md)、[目标证据与现场验收](docs/preview-10-acceptance.md)。旧 [Preview 9](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.9) 保持原样。

本版加入默认关闭的实验射频AES-256管理、密钥事务回滚和控制器崩溃恢复。实际Host双时隙密文串口回读与19项真实ARM64 systemd隔离检查通过；Motorola XiR E8268i、Hytera G36、AnyTone AT-D878UVII Plus 的实际互通仍待现场测试。当前不解密加密手台上行，该类上行在启用时拒绝上传；不开启则继续普通明文DMR。[配置与范围](docs/rf-privacy-admin.md)。

系统账户 `pi-star / raspberry`，已启用SSH，无需显示器创建系统账户；Web首次单独创建管理员。`/settings`独立管理，四步`/setup`包含手动Wi-Fi地区、BM服务器/密码、频率、板卡检测、OLED、风扇、联系人与国旗。电脑用`/dashboard`，开机屏用`/screen`，灰色主体不闪烁。保留完整面板较粗字体、七种OLED配置与常见英寸尺寸、默认30秒1像素微移、默认关闭的RF ID白名单和简体中文/English。

77项镜像内ARM64应用、30项出厂、80项完整桌面冷启动检查全部通过；23项公开附件核验通过。压缩1,640,739,632字节、原始12GiB；本地完整解压和GitHub重组摘要一致。[发布核验](docs/validation/preview-10/public-release-verification.json)。2026-12-08刷新全部配置软件源后，1,665包无待升级/held，Pi5内核6.18.65+rpt-rpi-2712；精确版本见packages.tsv。

现机仍保持此前9-dev热更新版本，用户已确认手台下行和OLED常规信息，已观测微移phase变化；本轮未改现机。完整新镜像重刷、BI7JTA发送、白名单上行、加密手台互通、物理断电、其他OLED实物及实体七英寸/触摸仍待现场验证。[性能短测](docs/pi5-performance-20261207.md)已完成并恢复业务。

本次开发增加双时隙 Caller 面板、最近 20 次通话、DMR ID / 姓名 / 登记国家查询、认证后保存配置、NTP / 时区、HDMI / DSI 显示准备，以及可共存的 Tailscale / Cloudflare 远程管理组件。DMR 资料年龄每小时检查一次，满三天后才下载并原子替换。

- [完整实机验收与只读报告](docs/first-hardware-test.md)
- [新增桌面运行与模拟关机验证](docs/runtime-validation.md)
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
