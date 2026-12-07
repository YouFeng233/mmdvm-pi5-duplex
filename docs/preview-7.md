# Preview 7 桌面镜像

本版将实机热更新中验证的板卡、BM 配置、独立管理页、OLED、风扇、Wi-Fi、联系人和国旗纳入出厂镜像。

另修复首次启动的页面分工：`/screen` 在尚未创建 Web 管理员时保持 Caller，不跳转设置，避免 kiosk 就绪检测反复重启。普通浏览器初次访问 `/dashboard` 跳到 `/setup`；以后在 `/settings` 管理。

## 首次设置向导

`/setup` 分为创建 Web 管理员、网络与地区、电台与屏幕、完成四步。系统账户保持预设的 `pi-star` / `raspberry`，Web 管理员独立创建。

网络步骤默认继续使用有线网络；选择 Wi-Fi 后必须手动选择实际国家／地区并点击应用，再保存需要连接的 SSID。地区没有预选值，不从呼号、IP 或时区推断；载入本地完整地区目录，目录读取失败时保留常用地区选项。切换网络或修改凭据后需要重新保存。

完成电台保存后展示完成页及实际检测状态；刷新仍保持完成状态。已有配置可在独立 `/settings` 页面继续修改，也可重新运行向导。

[16 项 ARM64 Chromium 隔离向导检查](validation/preview-7/wizard-browser-verification.json)通过：实际创建临时管理员，验证手动地区和显式应用、未保存 SSID 的拦截、有线跳过、完成页与刷新持久化，以及完整管理页。测试控制器为 dry-run，不修改实机的网络和电台配置。

![向导完成页（模拟配置）](validation/preview-7/wizard-complete.png)

## 核心与镜像构建

Host 锁定 `728313877fe10c223512550471870ce163fa4d10`，Gateway 保持 `d75d466c4bb4168a67ea6b36b006a05865b87f97`，已核对上游 HEAD。Host 纳入 [MQTT 消息排队至主循环的并发修复](https://github.com/g4klx/MMDVM-Host/commit/56afc406fde46d06931c65047bb9e6286f5a87d9)与 [DMR Talker Alias 类型转换修正](https://github.com/g4klx/MMDVM-Host/commit/728313877fe10c223512550471870ce163fa4d10)；DMR-only 与旧 HS 设频兼容补丁保留。

所有生成路径校验当前上游锁、补丁与二进制摘要后替换核心。完整安装 / finalizer / 旧公开镜像 revision 统一安装外设依赖、服务用户、新增服务和启动配置。revision 必须挂载对应源码包，并检查没有旧的用户射频 INI、Wi-Fi profile、外设设置或 Web 账户。

## 已完成的构建前验证

- [50 项 Pi ARM64 应用测试](validation/preview-7/prebuild-arm64-tests.txt)通过。
- [真实核心与 MQTT smoke](validation/preview-7/core-smoke.json)通过，包括双时隙、历史和 SIGTERM 退出。
- [新 Host 的旧 HS 帧测试](validation/preview-7/legacy-frame.json)通过：433 MHz 兼容占位值，随后进入 SET_CONFIG；附实际二进制 SHA-256。
- 4 项安装器测试验证过期补丁 / 上游锁、错误架构和篡改 Gateway 被拒绝，且在验证失败前不替换 Host。
- 实机 Chromium 隔离首次访问测试：未创建账户的屏幕页保持 Caller，普通面板进入独立设置引导。图片只含模拟身份。

![无 Web 账户时的屏幕页](validation/preview-7/first-boot-screen.png)

![普通浏览器首次设置引导](validation/preview-7/first-boot-guide.png)

包含新向导的完整候选镜像已通过 [53 项完整冷启动检查](validation/preview-7/gui-cold-boot-verification.json)、[26 项出厂检查](validation/preview-7/public-factory-checks.json)和压缩文件解压回读校验；模拟系统正常关机。稳定软件源本轮升级 13 个软件包、新增 5 个 OLED 依赖，1,665 个已安装包的核对结果为无剩余升级或 held；见[升级记录](validation/preview-7/upgrade-verification.json)。

[Preview 7 已发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.7)，下载 `.img.xz` 后按附件 `README-preview-7.md` 使用 Rufus 或自定义镜像方式写入 TF 卡。压缩大小 1,622,199,432 字节，解压后 12 GiB，首次启动扩容。

压缩 SHA-256：`bd56e6b329c51ca5b7c48053872134811a2d529be4c0e8c1cb408b4cd0683edf`。21 个公开附件的大小与服务端摘要见[发布核验](validation/preview-7/public-release-verification.json)。完整镜像的 Pi 5 重新刷卡、实体 OLED / 七英寸屏和手台双向通话仍待实际验收。

[目标对应证据与现场验收步骤](preview-7-acceptance.md)。

[匿名下载与源码标签核验](validation/preview-7/anonymous-download-verification.json)、[镜像与源码文件一致性](validation/preview-7/source-consistency.json)。

## 此设备的 OLED 选择

本次实机的 SSD1306 候选曾全屏蓝色，改用 **SH1106 128×64、总线 1、地址 0x3C** 后，用户已确认可见 `128*64` 和条纹测试图。当前保留亮度 20%，测试模式已关闭，发送 Caller 信息。重刷后可在向导的 OLED 设置中选择这组参数，关闭测试图并保存；出厂默认仍为关闭，其他板卡按各自型号选择。见[实机记录](validation/live-20261207/oled-sh1106-caller.json)。
