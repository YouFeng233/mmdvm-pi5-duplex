# v0.1.0-preview.2 · 实验性可刷卡镜像

这是 Raspberry Pi 5 的 ARM64 Wayland 桌面 DMR 开发预览，供使用独立测试卡验证。Pi 5 原生启动、UART、双时隙语音/BER、PoE/风扇、屏幕与触摸仍待实机测试。

## 下载与安装

从本仓库的 [Releases](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases) 下载 `MMDVM-Pi5-DMR-Desktop-v0.1.0-preview.2.img.xz` 和 `SHA256SUMS`，核对 SHA-256。使用 Raspberry Pi Imager 的自定义镜像功能，将该文件写入 32 GB 或更大的测试 TF 卡。写入会清空所选卡。镜像原始大小为 12 GiB；首次启动扩容及官方个人账户向导需实机确认。

首次启动接显示器、键盘和网络，按官方向导创建自己的系统管理员。完成后重启，设计为进入专用屏幕用户并自动打开本机 Caller 面板。若自动桌面尚不能工作，可先以自己的系统账户进入桌面，打开 `http://127.0.0.1:8080/`。本地页面创建独立 Web 管理员，再填写呼号、DMR ID、频率、色码和自己的 BrandMeister Hotspot Security 密码。配置前 Host 保持未启用。没有默认 Web 用户或密码。

局域网 `http://设备地址/` 仅供查看通话；管理设置使用本机页面，或自行绑定并配置 HTTPS 的 Tailscale / Cloudflare 入口。远程服务默认关闭。

## 用户资料与显示

公开镜像不预装 RadioID 用户目录。首次联网后定时任务通常在约 3–8 分钟内开始下载；下载完成前仍显示 DMR ID。此后每小时检查资料年龄，满 72 小时才更新，失败保留旧版。姓名与国家来自登记资料，不能代表通联者当前所在地。

屏幕支持准备和限制见 [屏幕方案](display-options.md)。官方 HDMI / DSI 保留自动检测；第三方 DSI、SPI 屏需要具体型号。远程账户配置见 [远程管理](remote-access.md)。

## 测试范围

应用与系统服务沿用 Preview 1 的 23 项 ARM64 测试、真实 broker 配置和 LightDM 配置解析验证；公开镜像另有五项出厂检查与 14 项全部通过的 QEMU 服务启动记录，随 Release 附件提供。QEMU 使用 raspi4b 兼容模型及测试专用硬件规避，未运行官方首次设置和图形桌面，不等于 Pi 5 实机验收。模拟器请求关机后曾发生 init-exit panic，关机尚未验收。

完整版本、固定上游提交和应用哈希见 `image-manifest.json`，所有软件包见 `packages.tsv`；[构建说明](rebuild-image.md) 与对应源码随仓库提供。

## 发布核对

14 个正式附件的 GitHub 服务器 SHA-256 和大小全部匹配本地记录；匿名镜像下载返回 HTTP 200，大小为 1,616,212,288 字节。公开发布前已清理临时传输分块。[发布核对记录](validation/preview-20261203/public-github-verification.json) 保留对应摘要和云端恢复工作流链接。

## 发布后补充验证

独立模拟电源配置下，14 项服务检查及正常 poweroff 已通过。原始测试记录仍保留；生产镜像的官方 watchdog 默认值未改变。首次自动登录浏览器在 ARM64 虚拟桌面中触发了密钥环提示，页面停在初始空白文档。新的运行时访客配置修复正在验证，Preview 2 镜像尚不包含它。进度与作用范围见[运行验证](runtime-validation.md)。
