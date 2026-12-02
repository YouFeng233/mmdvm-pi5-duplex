# 新版 DMR 桌面镜像

目标是官方 Raspberry Pi OS 普通桌面版 ARM64、稳定更新渠道、DMR 专用 Host/Gateway、双时隙状态、最近 20 次通话，以及开机自动全屏打开本机 Web 面板。现有 TF 卡不迁移配置；板载 MCU 不刷写。

## 系统结构

- systemd 管理 Host、Gateway、MQTT broker 和面板服务。
- 面板只读服务以普通用户运行；数据保存在 SQLite，断网可查看历史。
- 事件采集适配固定上游版本的 MQTT JSON，不解析原厂旧版 PHP 页面。
- 桌面会话通过 kiosk 启动器等待本地服务，再启动 Chromium 全屏显示。
- BrandMeister 网络在身份、密码与射频参数配置完成前关闭。
- 管理动作采用独立、受限的提交接口，查看页面不触发更新或服务控制。

## 验证层级

1. Windows 原生：数据模型、事件乱序和重复、持久化、HTTP 只读界面。
2. Docker ARM64：实际编译、二进制架构、虚拟 modem、本机 UDP、MQTT 和面板端到端数据。
3. QEMU：通用 ARM64 Linux 启动和服务测试；不能据此宣称 Pi 5 的 GPIO 或射频通过。
4. Pi 5：原生启动、UART、显示屏、BrandMeister、双时隙语音与 BER。

构建与验证记录随实现更新。本文件是进行中的设计，不是已完成镜像的发布说明。
