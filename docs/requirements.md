# 镜像需求与验收表

> 表中镜像和验收结果按 Preview 阶段保留。TS2 上行及录音已在后续实机验收，TS1 本轮免实发。当前版本与验收边界见[开发交接](CODEX_HANDOFF.md)。

目标设备：Raspberry Pi 5，实机 4 GB 内存，32 GB TF 卡，BI7JTA 双工板，VHF/UHF，PoE HAT 与风扇，后续七英寸显示器。系统和应用采用构建时的软件源稳定版本，主机程序均为 ARM64；精确版本以发布的 packages.tsv 为准。Preview14完整镜像已发布为可刷卡开发预览，支持无显示器安装和全量系统包更新，以下明确区分软件检查与实机验收。

| 需求 | 实现方向 | 验收 |
| --- | --- | --- |
| DMR 12.5 kHz、TS1/TS2、色码 | Host DMR 专用构建；色码 0–15；双时隙分别管理 | 用户已确认手台收到 BM Group 对话；手台上行和完整双向仍待测 |
| VHF/UHF | 校验 VHF/UHF 参数；不凭软件改动宣称硬件全频覆盖 | 板卡型号、滤波与天线确认后测试 |
| DMR 用户资料 | RadioID 姓名和登记国家；三天自动更新，校验后原子发布 | 实机刷新 319,098 条资料、更新失败和三天内跳过验证 |
| HDMI 与 DSI | 官方自动识别与 Wayland 设置，横竖屏适配 | 四种尺寸 UI 检查；实际输出和触摸待实机验证 |
| 桌面与 Web Caller | 同一服务，本地全屏与局域网访问；最近 20 次通话 | 多分辨率检查、双时隙与离线历史测试；完整 ARM64 Wayland/Chromium 800×480 实际渲染通过 |
| 开机自动浏览器 | 桌面自动登录低权限屏幕用户，等待本地服务后启动 Chromium kiosk | Preview14完整镜像的188项完整桌面与签名索引检查，包括 SSH、四步首次网页引导、更新后工具执行与浏览器崩溃恢复通过；Preview 5 跳过系统账户向导；实机 LightDM 已启动且屏幕用户自动启动 Chromium；实体七英寸输出仍待验证 |
| 修改配置需账号密码 | 无默认 Web 管理员；本机或可信局域网首次创建；口令哈希、会话、CSRF、速率限制 | 自动测试及实际 ARM64 浏览器创建管理员、登录、保存设置、退出、重启清除登录通过 |
| 公共 Caller 页面 | 无需登录的只读 API；不返回密码/凭据 | 公共接口泄漏与写入拦截测试 |
| Tailscale 与 Cloudflare Tunnel 共存 | 分别安装管理；不互斥；SSH 工具配置，尚无 Web 配置页；绑定前不提供外部入口 | 双来源、权限及启动失败回滚自动检查通过；用户账户绑定与外网连通待验证 |
| 保留配置的网络更新 | `/settings/updates` 使用 HTTPS 签名索引与独立更新器；保留 Web 管理员及设置；失败恢复旧应用 | Preview13 成品副本的安装、健康失败回滚、工作进程退出后恢复通过；实际 Pi 临时目录核验公共索引通过且未安装。[整机中断重启180项通过](validation/preview-13/reboot/README.md)；不等同物理断电。首次从旧版需刷卡，内核/系统包/原生核心仍以完整镜像交付 |
| DDNS | ddclient 可选服务，不自动开路由端口 | 配置 provider 后解析验收 |
| 远程桌面 | Raspberry Pi Connect 或 WayVNC 经私有网络 | 设置认证后验证桌面控制 |
| NTP 与时区 | systemd-timesyncd；IANA 时区，数据内部用 UTC | 实际浏览器配置保存与系统时区切换通过；实机联网 NTP 同步已验证 |
| PoE 和风扇 | 官方驱动，三组可保存的自动散热阈值 | 实机确认风扇提速、约 45–46 °C；Web 改动不重启 DMR；PoE 供电实物待确认 |
| 独立管理员页 | `/settings` / `/setup`，密码留空保留 | 已在实机热更新；浏览器与 HTTP 认证、保存、回滚检查通过 |
| Wi-Fi | 首次向导手动地区、有线跳过、无线启用、SSID / 密码 / 隐藏网络 | NetworkManager 离线解析和回滚检查通过；实机无线暂关闭，待用户选择地区和网络 |
| OLED | 七种I²C配置，标常见英寸尺寸，128×32/64/128，独立服务与30秒1像素微移 | 实机 I²C-1 的 0x3C 有应答；真实 luma 驱动模拟 I²C 测试通过，64px 显示 IP / 温度 / TS 目标 / Caller ID；用户已确认 SH1106 128×64 正常显示信息；各字段与实际通话逐项核对仍待完成 |
| 国家国旗 | 公开 RadioID 登记国家与本地 ISO SVG | 249 个本地国旗，800×480 Chromium 实际渲染通过；未知国家保留文字 |
| TF 卡容量 | 成品小于 32 GB 标称容量，首次启动扩容 | 原始镜像 12 GiB，压缩1,667,786,856字节；此前32 GB卡实机首次扩容已验证，根分区约 30.8 GB |
| RF DMR ID 白名单 | 默认关闭、最多500个基础ID、启用须非空、关闭保留名单 | 原生C++500ID、RF边界审查、真实ARM64双工Host→Gateway→假主服务器12组上行/4组下行、完整冷启动保存/关闭与实机热更新通过；手台上行待测 |
| 多语言 | 简体中文/English；设备默认和浏览器偏好 | 本版188项完整桌面与签名索引检查中的语言场景验证切换及重启后保留 |
| 安全 | 系统账户按要求预设 pi-star / raspberry，Web 无默认密码；不开放数据库/MQTT、不默认开公网端口、最小权限 | 本版214项镜像内ARM64应用、31项出厂和188项完整桌面与签名索引检查通过；RPC/NFS关闭，公网隧道默认未绑定，SSH按预设局域网策略启用 |

RealVNC 是远程桌面举例；Wayland 桌面优先核对官方 Connect/WayVNC 兼容性。进度持续记录，验收列不代表已经通过。

完整证据见 [运行验证](runtime-validation.md)。模拟器采用 raspi4b、无 GPU compositor、早期账户向导夹具（Preview 5 改为生产预设账户）及私有 PTY，不等同于真实 Pi 5 / BI7JTA 收发验收。

[Preview 7 目标证据与现场步骤](preview-7-acceptance.md)。

Preview 8 开发版已在现机热更新：射频 DMR ID 白名单（手动开关、默认关闭）与中英文界面；公开 Preview 7 镜像不含这两项。详见[新增功能与验证](preview-8.md)。

## 可选射频加密（Preview 11 development 默认关闭的实验功能）

用户要求默认关闭、可手动选择，用于同一系统在中国和澳大利亚部署。目标链路是 BrandMeister 明文下行 → 树莓派加密 → MMDVM 双工板射频发射 → 手台解密。不能以转发已有加密帧或仅增加密码输入框作为实现证明。所在地、频段和许可条件分别核对，地区选择不代表获得加密发射许可。

手台按用户提供名称记录：Motorola XiR E8268i、Hytera G36、AnyTone AT-D878UVII Plus。摩托罗拉完整型号未在所查官方资料中匹配，不能直接套用 E8628i 的功能表。AnyTone 厂商页面明确列出 AES256；另两台及三方互通需要核实实际写频软件、功能授权和固件。

实现验收要求：

- 默认关闭时，现有明文语音、双时隙、白名单及保存配置行为保持一致。
- 开启后必须真正生成指定算法的语音密文及 DMR 隐私信令；正确处理 Key ID、每次通话初始化、迟入、丢帧和 TS1/TS2 独立状态。
- 密钥仅管理员配置、受限文件保存；公共 API、日志和备份证据不得返回密钥；空白保留与显式删除需区分。
- 算法和手台兼容性通过标准测试向量及实际手台验证，不能仅凭双方写着 AES 就宣称互通。
- 如需加密手台上行进入明文 BM 网络，单独实现反向解密；当前明确提出的首要范围为下行加密。
- 加密配置缺失或失败时，启用的加密通道不得自动退回明文发射。

Preview 9 不含射频加密；Preview 10 development 已接入默认关闭的实验核心与管理员配置，并通过77项镜像内应用、30项出厂和80项完整冷启动检查。独立离线原型已实现完整语音突发转换与迟入 MI，并通过 [ARM64 向量检查](validation/rf-privacy/voice-primitive-arm64.json)；独立 [MI 持久预留](validation/rf-privacy/mi-allocator-arm64.json)已有并发与故障验证；LC/PI/嵌入信令的独立 [Host 编码适配器](validation/rf-privacy/privacy-signalling-arm64.json)也已有验证；实际 Host 通话/时隙/队列已由独立实验构建接入，并通过[最终串口回读](validation/rf-privacy/host-wire-arm64.json)：关闭时原样、双时隙并发、迟入/缺帧、MI 重启及错误配置拒绝。[扩展检查](validation/rf-privacy/host-wire-extended-arm64.json)又覆盖网络来源队列拥塞、看门狗/超时恢复及本地生成别名。[abort 修复](validation/rf-privacy/host-abort-arm64.json)又通过网络/RF 双来源、双时隙拥塞恢复、缓存清除和 MI 不回收检查。一次性整帧串口abort EIO已通过[四组专项](rf-privacy-abort-failure-test.md)。管理员密钥的Pi5实体服务验收、部分写入/持续串口故障与强制停止、网络别名优先级、真实手台及断电恢复仍待完成。开发预览已提供实验功能，不宣称完成真实板卡或手台互通验收。

参考：[AnyTone 官方产品页](https://www.anytone.net/video/products-detail-935380)、[Motorola 官方 E8600i 系列资料（不作为 E8268i 已验证证据）](https://www.motorolasolutions.com/content/dam/msi/docs/zh_cn/mototrbo/NEW_XiR_E8600i_cn_web_2020.pdf)、[澳大利亚 ACMA 操作要求](https://www.acma.gov.au/amateur-radio-operating-procedures)。

管理员密钥控制与网页配置已在隔离环境接入，见[配置与恢复](rf-privacy-admin.md)。留空保留、显式删除、能力门禁、私有文件、事务失败回滚与启动恢复、认证／CSRF／响应脱敏及中英文界面已有检查。管理员写入器到实际 Host 的双时隙串口回读通过；早期单元/浏览器记录的服务动作仍受控模拟或 dry-run；另有下文真实systemd联调。两者均不能作为Pi5实机改密钥验收。

[真实服务联调](rf-privacy-systemd-test.md)已补充 ARM64 QEMU 内的 19 项 systemd 检查，包括实际服务用户／权限、密钥轮换、启动失败回滚和控制器进程崩溃恢复。这里不使用模拟 systemctl，硬件／BM 仍是本地夹具；现机未更新；新开发镜像已发布，见[Preview 10说明](preview-10.md)。

[Preview 11](preview-11.md)已纳入异常密钥FIFO路径阻塞修复：20项原生加载检查与612个最终语音突发的完整Host回归通过，77/30/80项镜像应用、出厂和桌面冷启动检查通过。现机未更新，真实硬件与手台范围不因软件测试而扩大。

[Preview 12](preview-12.md)纳入已在现机热更新的通信诊断与活动Caller清理修复，83/30/80项镜像应用、出厂与完整桌面冷启动检查及23项发布附件核对通过。原生核心沿用Preview11，现机仍保持原核心；实体硬件验收范围不因这些软件验证而扩大。

[Preview 13](preview-13.md)增加独立应用更新器与公开签名索引，211/30/167项镜像内应用、出厂与完整桌面更新链检查通过；本表首段和对应行已同步。历史版本段落保留原版本检查数。整机中断重启的缓存模式问题与受控复现见[取证记录](validation/update-cache-forensics/README.md)；后续[同盘中断重启180项检查](validation/preview-13/reboot/README.md)已通过，物理断电仍待验收。

Preview13 成品只读提取的297个应用文件与两个核心摘要匹配后，[Caller/白名单链路](validation/preview-13/caller-pipeline-arm64.json)12组上行与4组下行通过；[来源记录](validation/preview-13/caller-pipeline-provenance.json)。包括未录入ID不上送且不显示活动、关闭白名单可通过、双时隙独立状态、呼号/国家查询、国旗资源及OLED软件渲染。此记录不替代真实手台、活动Caller浏览器DOM或实体屏幕测试。

Preview13 [活动Caller浏览器呈现](validation/preview-13/caller-browser/README.md)补充15项实际ARM64 Chromium DOM/CSS检查，合计129项流程通过及正常关机；合成API响应验证界面，不替代前述独立MQTT链路或实体屏幕。三张中英文七英寸及电脑面板截图已视觉检查。

实机补充核对发现缺少当前调用的初始化日志时会误报板卡断线；[未知诊断修复](validation/diagnostics-evidence-unknown/README.md)已进入main并热部署现场9-dev，仅重启控制服务，未更换原生核心。修复后状态为“通信状态未知”、BM仍连接；不能将这个状态视为实际射频健康证明。Preview13公开附件仍含旧行为，后续版本交付修复。

[Preview14应用更新](preview-14.md)已公开并激活序号2签名索引，交付诊断未知态修复。Preview13出厂公钥及独立运行时安装正式包的112项流程检查、更新后214项应用测试（无跳过）通过；实际Pi用临时Preview13客户端取得公共索引与包并核对297个载荷通过，没有生产安装或服务变化。它不是完整TF镜像，不包含源代码中独立规划命令的修正。

[Preview14完整镜像](preview-14-image.md)预装签名应用序号2及修正后的独立规划命令，214/31/188项检查通过；详见[按原始目标整理的交付表](preview-14-delivery.md)。现机未重刷，真实射频、未来七英寸和Cloudflare账户绑定范围保持分别说明。
