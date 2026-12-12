# DMR Desk 0.1.2-dev.12 · SIP 多账号与单线路切换

登录管理页后打开「SIP 电话」或访问 `/settings/sip`。未登录时只显示登录入口。桌面和手机均可使用。状态页每 5 秒刷新，隐藏标签页时暂停。刷新不会注册线路、发起通话或更改无线设置。

- 线路状态来自本机可选的 SIP 常驻进程。显示当前状态、运行时长、此次进程确认的续注册次数和开机自启状态。未安装该服务时仍可使用其余功能。
- TS1 和 TS2 显示当前 DMR 业务。状态未知时显示横线。话组活动不代表电话已经接通。
- 两个手机号预设只支持澳洲手机号。网页保存、修改和清除都需要管理员会话。号码存放在本机 `/etc/mmdvm-dmr/sip-presets.json`，权限为 0600，私有配置备份可能包含该文件。管理接口只回显末四位。请使用可信网络或 HTTPS。
- **真实外呼、手台响铃和无线电话桥接均未启用。** 本版不包含运营商账号、联系人数据或 SIP 服务安装包。现役网关尚未隔离电话联系人，不要用实体手台按 PTT 试拨。详见 [SIP 实验进度](../labs/sip/README.md)。

## 单线路账号管理

在「线路账号」点击「添加账号」，可保存 8 个新账号和一条原有线路。建议用备注区分同一运营商的不同账号。保存后列表仅显示备注、运营商、服务器、端口、传输方式和脱敏用户名。保存不会发起注册。

- 点击「切换并注册」并确认后，系统才会停止原线路、尝试注册所选账号。一次只运行一个 SIP 进程。新账号首次注册失败会尝试恢复原线路，若之前已经停用则维持停用。以顶部实时状态为准。
- 点击「停用」会停止当前线路并关闭开机自启。保留账号，后续点击「启用并注册」可恢复注册和开机自启。仅能删除未选中的新增账号。需要更换密码时，先停用、删除该新增账号再重新添加。原有线路可以切换回来，网页不提供删除操作。
- 自定义服务器支持域名或 IPv4、端口 1–65535、UDP 或 TCP，以及独立认证用户名和 SIP 域。本版未实现 TLS 和独立出站代理。使用前请核对运营商是否允许自带设备。
- [Aussie Broadband](https://www.aussiebroadband.com.au/help-centre/phone/byo-voip-settings/) 和 [VoIPline AU](https://www.voipline.net.au/knowledge-base/article/360001084436) 提供预填值，请以账号门户为准。[Crazytel](https://knowledge.crazytel.com.au/en/knowledgebase/article/fanvil-x7-manual-provisioning-guide) 默认 UDP 5060，填写中继分配的域名。[VoIP.ms](https://wiki.voip.ms/article/SipWarp) 需选对应节点。[Telstra](https://www.telstra.com.au/support/internet-and-home-phone/general-nbn-settings) 和 [Optus](https://www.optus.com.au/internet/nbn) 提供手填模板，未用真实账号验证。
- 账号凭据由本机 systemd-creds 加密，配置文件为 `/etc/mmdvm-dmr/sip-profile.json`，权限 0600。备注和服务器等标签以明文保存，请勿在备注中填写密码。HTTP 访问时传输未加密，建议使用 HTTPS 或 SSH 隧道。
- 账号切换需要独立安装的新版 SIP 服务、原始加密线路凭据及 `dmr-sip-switch.service`。仅安装应用包的设备可以先保存账号。完整服务源码见 [SIP 实验进度](../labs/sip/README.md)。

## 安装与核验

开发渠道应用包序号 15。已装对应公钥和更新运行时 schema 2 的兼容 Pi 5 ARM64 Debian 13 系统，可在软件更新页上传签名 `application.zip`。等待通话与录音空闲，管理、录音和 OLED 服务会短暂维护，无需重新刷卡。正式渠道保持不变。

ARM64 隔离环境通过 25 项 HTTP 和 SIP 测试，并核对语言目录。浏览器使用模拟数据验证保存、切换、停用、删除和跨标签页退出。实机核对了 370 个签名文件、常驻注册、原有无线进程和录音采集。新账号使用隔离注册服务器验证 UDP 和 TCP，未切换真实运营商。
