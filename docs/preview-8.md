# Preview 8 开发版：射频白名单与多语言

已通过 SSH 安装到现机，应用版本 `0.1.0-preview.8-dev`。[Preview 8 完整可刷镜像已发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.8)，包含本页两项功能；64 项完整冷启动及 24 个公开附件哈希、匿名下载均已核对。

## 手动开关的射频白名单

打开 `/settings` 的“射频接入白名单”，录入手台自身的基础 DMR ID，再勾选开关并保存。每行一个，也可使用逗号或空格；最多 500 个，重复项自动合并。不要填写热点的 ESSID 扩展 ID。“加入本机 DMR ID”按钮会加入电台身份栏的基础 ID。

默认关闭。启用必须有至少一个有效 ID，避免原生空名单表示放行的歧义。关闭开关保留已保存名单。开启或修改名单会短暂重启 DMR 服务；仅保存界面语言不重启 DMR 或 OLED。

名单接入 Host 原生 `[DMR] WhiteList`，在射频来源校验处拒绝未录入 ID，包括语音起始、迟入、数据和相关控制路径；BM 网络下行不使用这项来源白名单检查。较长名单自动拆为原生解析器可完整读取的多行。

这是 DMR ID 过滤，不是手台硬件认证；其他设备可以使用相同 ID。它也不会给语音加密。现机更新没有自动启用名单或替用户录入 ID。

## 简体中文与英文

页面顶部可切换语言，覆盖普通面板、屏幕页、登录、四步向导、管理设置、诊断和常见错误。切换会刷新页面，请先保存未提交的设置。每个浏览器记住自己的选择；URL `?lang=en` / `?lang=zh-CN` 可指定语言。

管理员可在“设备默认界面语言”保存开机屏和新浏览器的默认语言；该值随系统配置持久化，浏览器自己的选择可覆盖它。默认中文。呼号、姓名、DMR ID 等通联数据保持原文，不把姓名当作界面文案翻译。

英文文案集中在 `dashboard/dmr_dashboard/static/i18n-en.json`；修改后运行 `python scripts/build-i18n.py` 生成零依赖脚本，`--check` 验证一致性。当前覆盖 317 条文案。

## 已验证范围

- [57 项树莓派 ARM64 应用检查](validation/preview-8/arm64-tests.txt)：校验、回滚、密码保留、语言独立保存和公开页面不泄露名单等。
- [真实上游 C++ 解析器与策略检查](validation/preview-8/rf-whitelist-native.json)：完整读取 500 个 ID，放行名单成员、拒绝名单外 ID，关闭后恢复；另审查 RF/网络路径边界。没有接入射频设备，不替代手台上行实测。
- [31 项 ARM64 Chromium 浏览器检查](validation/preview-8/browser-verification.json)：名单输入/保存/回读/关闭、首启向导、英文错误、语言切换、默认语言与 800×480 布局。截图仅含合成数据。
- [实机热更新核对](validation/preview-8/hot-update.json)：285 个应用文件逐一验证；频率、密码、账户与当前配置保留，Host/Gateway/OLED invocation 不变，BM 仍连接，板卡已初始化。

![英文屏幕页，合成通联数据](validation/preview-8/english-screen.png)

![英文管理页](validation/preview-8/english-settings.png)

用户已确认现机 BM 下行可听到、SH1106 OLED 正式信息可见。名单启用后的实际手台上行、完整新镜像重刷和未来七英寸实体屏仍待验证。

## 本次完整镜像的核心更新

Host 固定到 `b5dc6af141b84a01cb023caf7de4f0dd5448490f`，Gateway 固定到 `dba831cc441d77b4e9743d198ce3971543b18f66`。纳入串口重新打开失败时保留端口对象的修复及上游远程命令改进；服务仍使用本地配置，未因此开启公网管理入口。保留 DMR-only 与旧 HS 设频兼容补丁。

[ARM64 构建记录](validation/preview-8/core-build.json)、[MQTT 集成检查](validation/preview-8/arm64-smoke.json)、[真实 Host 的 PTY 初始化帧回归](validation/preview-8/legacy-frame-latest.json)均已通过。PTY 测试垫片仅补足虚拟终端没有的控制线 ioctl，不替代实际板卡测试。新版核心尚未安装到现机。

可选射频加密的新增范围与尚未完成的验收列在[需求表](requirements.md#可选射频加密新增需求尚未实现)，本次不宣称已实现。

[完整镜像 64 项冷启动记录](validation/preview-8/gui-cold-boot-verification.json)包括白名单开关、中英文与默认语言在浏览器重启后保留；[目标逐项核对与现场步骤](preview-8-acceptance.md)。
