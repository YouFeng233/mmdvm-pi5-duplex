# 2026-12-07 实机热更新

本次是 Preview 6 安装后的 SSH 热更新，源码版本 `0.1.0-preview.7-dev`，尚未生成 Preview 7 可刷镜像。旧 Release 和附件保持不变。

## 已修复的实机问题

- DMR-only Host 的 legacy SET_FREQ 帧曾把未启用的 POCSAG 频率字段填为 0。HS 1.6.1 固件仍会校验该字段，返回 NAK。现在使用兼容占位值 433 MHz，不启用 POCSAG，也不更改用户实际 RX / TX 频率。
- 新版 DMRGateway 从自己的 `[Info]` 读取呼号、RX / TX、色码、双工和时隙。此前配置遗漏该段，导致默认呼号 / 零频率上报并被 BM 拒绝。现在完整生成，实机确认连接恢复。
- ESSID 的 None / 0 使用基础 DMR ID；01–99 仅作为网络 ID 后缀，General 保持基础 ID。
- Gateway 密码加引号，保护 `#` 和空格；Web 从不回显密码，明确提示“已保存，留空保留”。空白提交保留旧密码。

## 新管理页

`/settings` 是独立页面；首次设置跳到 `/setup`。保留原管理员与配置，不再弹出设置对话框。沿用灰底表格、Source Sans Pro / Inconsolata 字体和小面积状态色。

服务器目录来自 [BrandMeister 官方 API](https://api.brandmeister.network/v2/master)，包含离线目录。Pi 后台每五分钟对经过校验的公网 IP 测 ICMP，页面立即读取缓存。延迟不是 DMR UDP 连通或认证成功的保证；ICMP 未响应会明确标记，仍可选择。支持自定义主机。

串口是否存在、当前 Host invocation 的版本握手 / 初始化、BM 连接、温度和风扇分别显示。页面刷新不会打开串口或触发发射。诊断通过固定 systemd / journal 命令读取，不提供任意命令执行。

## OLED

提供 SSD1306 128×64 / 128×32、SH1106 128×64、SSD1309 128×64；I²C 总线、0x3C / 0x3D、180° 旋转、亮度、反色、测试图均可在 Web 选择。

独立的 `dmr-oled` 服务使用 Debian `python3-luma.oled` 和内核 I²C。默认关闭；启用失败不阻断 DMR。小屏单独改动只重启 OLED。128×64 页面显示本机呼号、温度、IPv4、两时隙 TG / 私呼目标及 Caller ID；128×32 保留紧凑信息。

仅支持直接接树莓派 I²C 的显示屏。驱动数据发送成功不能自动确认控制器型号，需用户观察实体测试图。接在 modem MCU 侧的屏幕需要核对板卡接线。

## 散热与验证

实机运行时及启动配置均提前到 40 / 43 / 46 / 50 °C 四档风扇阈值；110 °C critical 保护未改。用户确认风扇提速，实测温度由约 55 °C 降至约 45 °C。实际温度仍取决于环境与散热接触。

- ARM64 Pi 上 41 项 dashboard 测试全部通过，包含四种真实 luma 驱动配模拟 I²C 的渲染 / 旋转、OLED-only 保存、密码保留、服务器目录过滤和 HTTP 认证测试。
- 后续新增当前 invocation 诊断测试通过；调整 OLED 的 IP / 温度布局后，4 项 OLED 测试再次通过。
- Pi 上 Chromium 无头渲染检查独立设置页桌面 / 手机布局与 800×480 七英寸页面，使用隔离模拟配置，未触碰真实 Web 管理账户。修复了浏览器预连接空闲超时的日志处理异常。
- 原 / 修复 Host 二进制在 Pi 上使用隔离 PTY 验证：原程序发送 0 并被模拟 HS 拒绝；修复版通过设频并进入 SET_CONFIG。测试 shim 仅用于 PTY，不部署到生产 Host。
- 实机确认：4 GB Pi 5、ARM64 内核 6.18.65+rpt-rpi-2712、TF 根分区扩容、双工板初始化、BM 已连接、风扇转动、I²C-1 已运行时启用。
- SSH 热更新未刷 modem MCU，未替换用户认证库；完整应用更新不重启 Host / Gateway。所有含真实配置的备份仅保存在设备 root 私有目录。

尚未验收：手台实际双向通话、OLED 实物型号与显示效果、七英寸实体屏、Tailscale / Cloudflare 用户账户连通。Wi-Fi、手动联系人更新和风扇档位的 Web 管理仍在后续迭代范围。
