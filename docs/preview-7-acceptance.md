# Preview 7 验收范围与现场步骤

本页区分完整候选镜像的自动验证和已安装设备的实机热测试。完整镜像的版本、源码提交与摘要以 Release 附件 `release-metadata.json`、`SHA256SUMS` 为准。

| 目标 | 已有证据 | 现场仍需确认 |
| --- | --- | --- |
| Pi 5 / ARM64、DMR 双工专用 | ARM64 核心执行、双时隙 MQTT 与旧 HS 帧回归；此前 Pi 5 实机读取板卡版本并连接 BM | 完整 Preview 7 重新刷卡后的初始化、手台双向通话与 BER |
| 新内核与软件包 | 正式软件源升级记录、1,665 个包、剩余升级与 held 均为 0；候选内核冷启动 | Pi 5 整卡重刷后的运行版本 |
| 无显示器首启 | 完整冷启动验证预设 `pi-star / raspberry`、SSH 密码登录与独立 Web 管理员 | 路由器可见 IP，实际局域网访问 |
| 首次配置地区与网络 | 四步向导；手动地区、显式应用、SSID 保存校验、有线跳过；16 项实机 Chromium 隔离检查 | 在实际使用地区应用 Wi-Fi 并连接自己的无线网络 |
| 独立管理页 | `/settings` 身份、频率、BM 服务器测速、密码保存提示、联系人、风扇与 OLED；认证和 CSRF 检查 | 自己的 BM 参数与服务器状态 |
| Caller、DMR ID 与国旗 | 双时隙、最近 20 次、登记资料与内置国旗；真实浏览器渲染与字体检查 | 手台和网络来话时实际显示正确 |
| 两类显示页面与开机打开 | `/dashboard`、`/screen`；完整桌面冷启动自动打开 Caller；800×480 等尺寸检查 | HDMI / DSI 实体图像、方向和触摸；见[屏幕方案](display-options.md) |
| OLED | 实机 I²C-1 的 0x3C 有应答；SSD1306 / SH1106 / SSD1309 驱动及独立服务；显示 IP、温度、TS1/2 TG / Caller ID 的绘制与驱动测试 | 控制器、接线、地址和实体内容；默认关闭，发送成功不能证明屏幕已点亮 |
| 散热配置 | 风扇三组阈值与开机恢复；实机读到转速，用户已确认明显加速 | 实际安装环境中的持续温度和噪声 |
| SSH 小更新、整卡后装 | 树莓派隔离测试及小更新已有记录；新镜像生成于独立文件 | 用户方便时再做整卡覆盖安装 |

完整候选的 [53 项冷启动检查](validation/preview-7/gui-cold-boot-verification.json)、[26 项出厂检查](validation/preview-7/public-factory-checks.json)、[升级记录](validation/preview-7/upgrade-verification.json)与[向导检查](validation/preview-7/wizard-browser-verification.json)可逐项查看。QEMU 使用 raspi4b 兼容环境；实体 Pi 5、射频和屏幕验收分别记录。

## 方便重刷时

1. 按 Release 的 `README-preview-7.md` 核对摘要并烧录。接有线网络，首启后从路由器查看地址，打开设备网页；无需显示器创建系统账户。
2. 跟随 `/setup` 创建 Web 管理员。继续有线可跳过无线；使用 Wi-Fi 时手动选择实际地区，应用后保存 SSID 和密码。
3. 填基础 DMR ID、ESSID、呼号、RX / TX、色码及 BM Hotspot Security 密码，选择服务器并保存。设置页应显示板卡“通信成功 · 初始化完成”和 BM“已连接”。只出现串口设备不代表已经握手。
4. 在自己计划使用的 TS1 / TS2 上分别验证手台上行与网络下行；核对对端实际听到声音、Caller / TG / ID、通话时长和质量指标。仅有服务器注册成功还不能证明完整语音链路。
5. 有 OLED 时在 Web 选型号、总线、地址并保存测试图，观察方向和显示；再关闭测试图，核对 IP、温度、两时隙目标和活动 Caller。只有直接连接 Pi I²C 的屏幕适用这些驱动，MCU 侧接屏需核对板卡接线。
6. 日后接七英寸屏，核对自动全屏打开 `/screen`、重启恢复、触摸和旋转。触摸四角都应与实际点击位置一致。

SSH 可运行 `sudo dmr-inspect` 收集只读证据。该命令不会打开 modem 串口或触发发射，也不会导出热点 / Wi-Fi 密码；结果可能含网络接口名称、屏幕输入设备等本机信息，分享前可自行检查。

现机已试运行 SSD1306 128×64 / I²C-1 / 0x3C，服务持续发送 Caller，且 BM 与双工板保持正常。见[实机试跑记录](validation/live-20261207/oled-caller-trial.json)。这是现有安装上的小配置测试，完整 Preview 7 的出厂 OLED 仍关闭；屏幕实际效果等待用户确认。

追加反馈：用户已确认 SH1106 测试图可见。已切回常规 Caller 模式，BM 保持连接；等待核对 IP / 温度 / TS1/TS2 的实体排版。[测试与切换记录](validation/live-20261207/oled-sh1106-caller.json)。

下行追加验收：用户已确认添加 BM Group 后手台能听到对话。后台 15 条真实网络通话的 ID、呼号、国家与本地国旗映射齐全。[记录](validation/live-20261207/downlink-and-caller.json)。手台 → 热点 → BM 的上行与对端听到音频尚未测试；本记录对应现有安装加热更新。

OLED 最新反馈：用户已看到常规信息，两个配置文件的测试开关均关闭；SH1106 配置保留。[用户反馈与配置核对](validation/live-20261207/oled-normal-user-confirmation.json)。手台上行仍未实测。
