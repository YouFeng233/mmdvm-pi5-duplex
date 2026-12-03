# Preview 5：无显示器安装与经典 Caller 页面

本版预览镜像基于官方 Raspberry Pi OS 桌面 ARM64，保留 DMR 专用 MMDVM-Host 与 DMRGateway。原始镜像 12 GiB，可用独立的 32 GB 或更大 TF 卡测试。系统、内核和已安装软件包沿用 Preview 3，本次集中完成无显示器配置与界面调整。

## 烧录与首次连接

1. 下载本版 `.img.xz` 和 `SHA256SUMS`，核对 SHA-256。用 Raspberry Pi Imager 选择自定义镜像、选中测试卡写入；这会清空所选卡。本版账户与 SSH 已预设，跳过 Imager 的账户、SSH 等自定义配置。
2. 插入树莓派，接网线和电源。无需显示器、键盘或系统账户向导。首次启动需等待扩容和服务启动，在路由器 DHCP 列表查找 `dmr-pi5` 的地址。
3. 同一局域网浏览器打开 `http://设备IP/`；支持 mDNS 的设备也可尝试 `http://dmr-pi5.local/`。首次访问自动引导创建独立 Web 管理员，Web 密码至少 12 个字符。Caller 首页可免登录查看，修改设置需要登录。
4. 如需终端维护，使用 `ssh pi-star@设备IP`，系统密码为 `raspberry`。系统账户与 Web 管理员相互独立。SSH 仅允许私有局域网、链路本地和 Tailscale 地址来源，禁止 root 登录；每台设备首次启动生成自己的 SSH 主机密钥。预设密码是公开的，完成安装后可自行更改。

无网线时需要提前准备 Wi-Fi 连接；此镜像不包含你的 Wi-Fi 密码，也不预设无线热点配置向导。首次实机网络与扩容仍需确认。

## BI7JTA 双工板与 BrandMeister

在网页设置中依次填写电台身份、双工射频与串口、BrandMeister、系统时间。填写自己的呼号、DMR ID、需要的 ESSID、合法收发频率和色码，启用 TS1 / TS2。Pi 5 GPIO UART 已准备，网页串口默认 `/dev/ttyAMA0`、速率 115200；仍需与板卡实际固件、接线和串口设备核对。

选择自己使用的 BrandMeister 主站，填写在 BrandMeister SelfCare 设置的 Hotspot Security 密码，再启用网络并保存。它与网站登录密码、SSH 密码和本机 Web 管理员密码不同。配置前 Host 不发起通联；保存后配置服务重启本机 DMR 服务。UART 和实际双时隙语音必须在实机验证。

## 页面与七英寸屏幕

- `/dashboard`：普通浏览器 Caller 面板；`/` 为兼容入口。
- `/screen`：七英寸大字页面，桌面开机自动打开此地址。
- 深灰表头、灰色内容、蓝色呼号和交替灰色历史行。来话仅在状态、时长小格显示颜色，整卡不换色、不闪烁。
- 正文与标题使用 Source Sans Pro，呼号与数字使用 Inconsolata，字体本地内置；中文使用系统中文字体。

有显示器时使用专用锁定账户 `dmr-screen` 自动进入 Wayland 桌面。HDMI、USB 触摸与官方 DSI 方案见 [屏幕说明](display-options.md)。第三方 DSI / SPI 屏需要按具体型号适配。

## 远程与资料

Tailscale 和 Cloudflare Tunnel 可同时配置，均需要你自己的账户；默认不建立外网通道。HTTPS 远程入口必须显式加入信任来源。首次 Web 管理员创建限定在本机或可信局域网入口。[远程管理](remote-access.md)。

公开镜像不预装个人 RadioID 目录；首次联网后定时下载，此后每小时检查，满 72 小时才更新，失败保留旧版。姓名和国家来自登记资料，不表示当前实际位置。

## 验证

31 项镜像内 ARM64 应用测试、18 项出厂状态检查、41 项完整模拟桌面冷启动检查全部通过，模拟器正常关机。验证覆盖预设账户的真实 SSH 密码登录（严格校验测试主机密钥）、局域网 Nginx 代理、首次网页引导、独立 Web 管理员、系统密码不被网页设置改动、字体加载、页面切换、配置保存、时区与浏览器崩溃恢复。详见 [冷启动记录](validation/preview-5/gui-cold-boot-verification.json)。

此版本直接使用生产预设账户，未替换系统账户向导。测试仍使用 raspi4b、无 GPU Wayland/pixman、测试专用 Chromium 参数和 PTY；无外部网络或真实 modem。Pi 5 原生启动、首次扩容、LightDM、UART、射频、PoE / 风扇、实体屏和真实远程账户连通仍待实机验收。
