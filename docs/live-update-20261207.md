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

补充实机[地址检测](validation/live-20261207/oled-address-probe.json)：I²C-1 的 `0x3C` 有应答，`0x3D` 未应答。地址检测当时型号配置为 `off`，服务状态为 disabled；该次检测没有初始化显示驱动或更改电台参数。地址应答尚不能识别 SSD1306 / SH1106 等控制器，也不能证明显示内容正确。

随后在现机试运行 SSD1306 128×64、I²C-1 / `0x3C` 的 Caller 显示：[持续状态核对](validation/live-20261207/oled-caller-trial.json)为 `sending`，BM 仍连接、板卡已初始化、Host / Gateway 保持运行。只重启 OLED，电台 INI 和两项 radio invocation 均未改变；旧 OLED / settings 备份只保留在设备 root 私有目录。当前等待用户观察屏幕，数据发送成功不代表已确认控制器与画面正确。完整 Preview 7 出厂仍默认关闭 OLED，由向导选择。

仅支持直接接树莓派 I²C 的显示屏。驱动数据发送成功不能自动确认控制器型号，需用户观察实体测试图。接在 modem MCU 侧的屏幕需要核对板卡接线。

## Wi-Fi、联系人与风扇管理

独立管理页新增：

- Wi-Fi 当前状态、附近网络、SSID / 密码 / 隐藏网络、实际国家／地区选择及启用入口。仅支持 WPA / WPA2 个人网络。密码只保存在 root-only NetworkManager keyfile，不放入命令行或响应；连接失败恢复旧配置，并尝试恢复之前的 Wi-Fi 连接。配置生成使用 NetworkManager 的离线解析器和 GLib 验证，未为测试切换实机网络。
- 实机无线软件开关原本关闭，尚未配置地区。用户确认实际使用地区前保持关闭，有线网络保持工作。地区服务在未配置时不改变无线状态。
- “立即更新联系人”通过独立服务下载公开 RadioID 表，校验成功才原子替换。后台仍每小时检查、满三天自动更新。实机手动刷新成功，319,098 条；内容相同时 SHA-256 保持不变，更新时间正常推进。
- 风扇提供均衡（45/50/55/60 °C）、优先降温（40/43/46/50 °C）、更强散热（35/38/42/46 °C）。仅改风扇配置不会重启 DMR 或 OLED。开机服务恢复选择，保留 critical trip。实机确认服务成功且已启用。
- 本地打包 249 个 ISO 国旗 SVG，Caller 和历史行按公开资料的登记国家显示；未知国家保留文字，不推断当前位置。素材来源与 MIT 许可见 [国旗资产说明](flag-assets.md)。页面不访问外部国旗 CDN。

## 散热与验证

实机运行时及启动配置均提前到 40 / 43 / 46 / 50 °C 四档风扇阈值；110 °C critical 保护未改。用户确认风扇提速，实测温度由约 55 °C 降至约 45 °C。实际温度仍取决于环境与散热接触。

- ARM64 Pi 上 41 项 dashboard 测试全部通过，包含四种真实 luma 驱动配模拟 I²C 的渲染 / 旋转、OLED-only 保存、密码保留、服务器目录过滤和 HTTP 认证测试。
- [49 项 ARM64 测试完整记录](validation/live-20261207/arm64-tests.txt)全部通过。[实机验证汇总](validation/live-20261207/verification.json)包含应用 283 个文件的完整性检查（0 个不一致）。新增风扇只改 active trips、Wi-Fi 特殊字符 / SSID 字节限制 / 失败回滚 / 地区白名单、国旗路径与管理接口认证。NetworkManager 离线解析及 GLib 验证保留含空格、反斜杠、# 的测试密码；修复无效地区响应码后，7 项 HTTP 测试复测通过。
- 当前 invocation 诊断测试通过；调整 OLED 的 IP / 温度布局后，4 项 OLED 测试再次通过。
- Pi 上 Chromium 无头渲染检查独立设置页桌面 / 手机布局与 800×480 七英寸页面，使用隔离模拟配置，未触碰真实 Web 管理账户。修复了浏览器预连接空闲超时的日志处理异常。
- 原 / 修复 Host 二进制在 Pi 上使用隔离 PTY 验证：原程序发送 0 并被模拟 HS 拒绝；修复版通过设频并进入 SET_CONFIG。测试 shim 仅用于 PTY，不部署到生产 Host。
- 实机确认：4 GB Pi 5、ARM64 内核 6.18.65+rpt-rpi-2712、TF 根分区扩容、双工板初始化、BM 已连接、风扇转动、I²C-1 已运行时启用。
- SSH 热更新未刷 modem MCU，未替换用户认证库；完整应用更新不重启 Host / Gateway。所有含真实配置的备份仅保存在设备 root 私有目录。

尚未验收：手台实际双向通话、OLED 实物型号与显示效果、七英寸实体屏、Tailscale / Cloudflare 用户账户连通。Wi-Fi 的实际入网待用户选择地区及网络后验证；OLED 实体效果仍需观察测试图。

## 七英寸模拟 Caller 截图

以下仅为隔离测试数据，800×480，完整历史列适配屏宽。

![七英寸页面模拟通话与本地国旗](validation/live-20261207/screen-demo-800x480.png)

## OLED 实物反馈后的候选调整

用户反馈 SSD1306 128×64 候选下小屏全屏蓝色。排查确认反色关闭，程序生成图像为 7,686 个黑像素 / 506 个亮像素，非全亮画面；仅一个 OLED 进程占用 I²C-1。现切换 SH1106 128×64、0x3C 测试图（边框、SH1106 字样、条纹），亮度 20%，服务已发送；电台 INI 和 Host / Gateway invocation 未改变。见[候选测试记录](validation/live-20261207/oled-sh1106-trial.json)。等待用户观察后决定是否采用该驱动，尚不能声称已修复显示。

驱动不匹配是显示异常的一种可能；参见 [Luma.OLED 官方故障排查](https://luma-oled.readthedocs.io/en/stable/troubleshooting.html)。当前证据不自动识别屏幕控制器，也不排除其他原因。

## SH1106 测试图获实体确认

用户确认看到 `128*64` 与下方斑马线，符合测试图内容。该设备采用 SH1106 128×64 / I²C-1 / 0x3C 配置可显示测试图；这不是控制器芯片 ID 的自动识别。随后已关闭测试图，保留亮度 20%，切回 IP、温度和 TS1/TS2 Caller；[状态记录](validation/live-20261207/oled-sh1106-caller.json)确认正常发送，BM 在线且电台配置与 Host / Gateway invocation 未改变。常规 Caller 的实体排版等待用户确认。

## 手台下行接收与真实 Caller 数据

用户在 BrandMeister 添加 Group 后确认手台能听到对话，已实际验证 BM → 热点射频下行 → 手台音频；用户明确尚未测试手台发射，因此上行和双向语音不标记通过。只读检查得到 15 条真实网络通话，15 条均有 DMR ID、已对应呼号、国家与本地国旗映射，抽查国旗端点返回成功。见[接收与数据记录](validation/live-20261207/downlink-and-caller.json)，其中不导出真实通联者的呼号、ID、TG 或设备地址。

## OLED 常规信息获用户反馈

退出测试后，配置曾在随后一次保存中重新变为测试模式；未确定保存来源。再次关闭后，用户已反馈“现在已经显示了一些信息”。只读核对 `settings.json` 与 `OLED.json` 的测试开关均为 false。保留 SH1106 128×64、I²C-1 / 0x3C、亮度 20%。见[常规信息反馈记录](validation/live-20261207/oled-normal-user-confirmation.json)。用户未逐项确认每一行文字，因此不把全部字段的实体排版标记通过。
