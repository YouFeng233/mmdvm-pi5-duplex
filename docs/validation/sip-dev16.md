# DMR Desk 0.1.2-dev.16 本地镜像验收

此开发候选沿用 v0.1.0 的系统、内核和电台二进制文件。基于 e6a3f6a 加入 dev.16 版本标记，使用 Preview 序号 19。仅在本地组装，未切换在线更新索引。

| 对象 | SHA-256 |
| --- | --- |
| v0.1.0 原始 IMG | 99f51a42842329c7d922712b6661b0295f9297d225ebc467c99943345dce97da |
| 签名应用包 | 6137620a94d7d8c4e2a02bd6e4e1cba918d4f23394183096c4626bdb45609cc0 |
| 开发 IMG（12,884,901,888 字节） | 8fb16253cab3dbac42f3ebd1094aed19f84c57e4ac8dc9cbf82e5ccbd94f765d |

工厂校验覆盖 372 个应用文件和固定更新器。离线回读通过，根分区通过 e2fsck -fn 五阶段检查。

## 架构与升级范围

- 面板管理账号和线路状态。新装系统应能从零个账号开始，凭据由目标机创建，出厂不注册电话线路。
- 常驻 SIP 注册与无线电话转接分别启用。已注册不能作为允许无线收发或外呼的依据。
- 保持本地电话编号与公共网络隔离。双时隙同时应答时只允许一个会话获胜，维护更新必须与通话互斥。
- 旧设备上的固定更新器仍需单独验证与录音服务的兼容性。新装测试不能代替原地升级和回滚测试。

## 仿真范围

使用 QEMU raspi4b、无网卡、只读 IMG 和临时 qcow2 层。为避免仿真看门狗复位，向测试 initramfs 追加启动脚本，仅向临时层写入 systemd 看门狗覆盖和检查脚本。测试指定内核启动参数，不覆盖 Pi 5 固件引导或真实硬件。

含 multi-user.target 的测试在 280 秒超时。应用恢复与控制服务已启动，NetworkManager 仍在启动，未完成面板验收。另观察到 cloud-init 配置合并警告和 EEPROM 检查失败。离线确认 pi-star 用户存在、SSH 已启用且未预置主机密钥。

单独拉起 dmr-control 和 dmr-dashboard，屏蔽 cloud-init 本地启动与主进程及 NetworkManager。保留和屏蔽 fstrim.service 的两次检查均输出 CHECK_PASS。两项应用服务均为 active，本机凭据密钥非空，未配置线路凭据和 SIP 无线策略，dmr-sip-line 为 disabled / inactive。SIP 包 SHA256SUMS 通过，应用版本为 dev.16，sip_status 显示已安装、无活动账号、线路停止。本机 HTTP 请求 /settings/sip 成功，未验证浏览器登录或真实 SIP 线路。

多用户复测仅在前一次多用户测试参数上增加 fstrim.service 屏蔽与 SSH 断言。上述应用检查通过，ssh.service 为 active，首次生成的 Ed25519 主机密钥文件非空，输出 CHECK_PASS。cloud-init 警告和 EEPROM 检查失败仍存在。尚未验证 Pi 5 实机启动、局域网远程登录、手台接听和真实外呼。此结果不作为正式版发布依据。
