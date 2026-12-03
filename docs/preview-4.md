# v0.1.0-preview.4 · Raspberry Pi 5 ARM64 DMR 桌面预览

**内部草稿：此大色块设计在发布前被新的灰色设计替代，未公开发布。请使用后续灰色版本。**

这是一份 12 GiB 原始镜像，适用于独立的 32 GB 或更大测试 TF 卡。Pi 5 原生启动、BI7JTA UART 与射频、PoE/风扇、七英寸实体屏及触摸仍待实机验收。

## 安装

下载 `.img.xz` 和 `SHA256SUMS`，核对 SHA-256 后，用 Raspberry Pi Imager 的自定义镜像功能写入测试卡。写卡会清空所选卡。首次启动接显示器、键盘和网络，完成官方账户向导，然后重启。首次向导及扩容仍需实机确认。

设计为由专用屏幕账户进入 Wayland 桌面并自动打开 `http://127.0.0.1:8080/screen`。本机页面首次创建独立 Web 管理员，再填写呼号、DMR ID、收发频率、色码、时隙以及自己的 BrandMeister Hotspot Security 密码。没有默认 Web 用户或密码；配置前 DMR Host 保持未启用。

局域网 `http://设备地址/` 可免登录查看 Caller 页面。修改配置使用本机页面，或自行绑定并配置 HTTPS 的 Tailscale / Cloudflare 入口。远程服务默认关闭，需要自己的账户、域名或 token。[远程管理说明](https://github.com/YouFeng233/mmdvm-pi5-duplex/blob/v0.1.0-preview.4/docs/remote-access.md)。

## 本版变化

- `/screen` 是七英寸大字屏幕页：浅色高对比底色、加粗呼号/姓名/国家/TG，TS1/TS2 活跃时使用绿/蓝底与黄色呼号。
- `/dashboard` 是普通浏览器完整面板；`/` 保留兼容入口。两种页面共用通话数据、历史、管理员和配置验证，顶部可以切换。
- 开机浏览器默认打开本机 `/screen`，保留 Guest 会话、私有管道与崩溃自动恢复。
- 系统、内核和软件包沿用 Preview 3；此次集中更新界面和开机地址。

## 用户资料与屏幕

公开镜像不预装 RadioID 用户目录。首次联网后定时任务通常在约 3–8 分钟内开始下载；未下载完成时显示 DMR ID。此后每小时检查，资料满 72 小时才更新，失败保留旧版。姓名与国家来自登记资料，不能代表通联者当前位置。

准备了 HDMI、USB 触摸和官方 DSI 显示方案。第三方 DSI、SPI 屏需要具体型号。[屏幕说明](https://github.com/YouFeng233/mmdvm-pi5-duplex/blob/v0.1.0-preview.4/docs/display-options.md)。

## 验证范围

镜像内 26 项 ARM64 应用测试和 13 项出厂状态检查通过。完整模拟桌面冷启动 30 项检查通过，包含自动打开 `/screen`、双向页面切换、实际渲染、登录、配置保存、时区及浏览器崩溃后的恢复和登录清除。模拟器正常关机。记录见 `gui-cold-boot-verification.json`。模拟环境使用 raspi4b、无 GPU Wayland/pixman、一次性个人账户向导夹具、测试专用 Chromium 参数和 PTY 串口；不接真实 modem，也不连接 DMR 主站。

软件包版本见 `packages.tsv`，应用与内核信息见 `image-manifest.json`。核心程序对应源码随附件和镜像提供。[实机测试步骤](https://github.com/YouFeng233/mmdvm-pi5-duplex/blob/v0.1.0-preview.4/docs/first-hardware-test.md)。
