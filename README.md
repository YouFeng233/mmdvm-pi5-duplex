# MMDVM Duplex Hotspot for Raspberry Pi 5

在 Raspberry Pi 5 上搭建 BI7JTA MMDVM 双工热点，当前开发范围为 DMR。记录可复现的硬件配置，并为后续修改主机程序、DMR 网关或 Web 面板做准备。

**当前状态为开发基线验证阶段。** 已完成厂商镜像配置研究、DMR 专用构建补丁和 x86_64 无射频启动验证，ARM64 构建及实机收发仍待验证。 尚未在本项目设备上验证 modem 通信、射频双工或两块 HAT 叠装。本仓库暂不发布可启动镜像或板载固件。

## 目标硬件

| 部件 | 当前记录 |
| --- | --- |
| Raspberry Pi 5 | 据记忆为 8 GB，开机后核对 |
| BI7JTA 双工板 | 待核对 PCB 丝印、硬件版本和接口，暂按 GPIO 双工热点 HAT 做资料准备 |
| 带风扇的 PoE HAT | 品牌、型号、Pi 5 兼容性以及叠装可行性待确认 |

## 从这里开始

- [本地 Codex 交接](docs/CODEX_HANDOFF.md)汇总会话背景、已完成结果、操作范围和原始镜像的后续研究任务。
- [组件清单](docs/components.md)说明硬件、DMR 核心、构建依赖，以及 MQTT、面板和屏幕的组合关系。
- [DMR 专用构建](docs/dmr-build.md)包含固定版本的构建脚本、DMR 补丁、配置模板、服务文件和验证范围。
- [DMR 开发研究](docs/dmr-development.md)记录 BI7JTA 镜像配置、启动依赖、上游接口差异和 DMR 精简顺序。
- [镜像与上游源码](docs/references.md)：官方镜像入口、适用场景，以及 Host、面板和板载固件的源码。
- [Pi 5 首次验证](docs/pi5-bring-up.md)：按 USB-C 供电、GPIO modem、双工、PoE 叠装的顺序分步验证，并记录可复现的配置。

**首个里程碑**：只接双工板，使用 USB-C 供电和单独的测试卡，确认 Pi 5 能读取 modem 的固件版本。先保留原有 SD 卡和射频板固件，跑通后再选择要修改的代码层。
