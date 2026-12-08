# Pi 5 首次实机验收

适用于新发布的 DMR 桌面镜像。建议使用 32 GB 或更大 TF 卡；整卡写入覆盖目标卡内容，可按自己的安装计划选择覆盖或测试卡。此前 Preview 6 加 SSH 热更新已验证 Pi 5 启动 / 扩容、双工板初始化、BM 连接及风扇。完整 Preview 12 development 重刷、双向语音、PoE供电、OLED/七英寸屏仍需现场检查；具体步骤见[Preview 12验收范围](preview-12-acceptance.md)。

1. 在 Raspberry Pi Imager 选择自定义 `.img.xz`，确认目标为测试卡后写入。Preview 5 起跳过 Imager 账户自定义，接网线启动即可；系统账户为 `pi-star / raspberry`，无需显示器或系统账户向导。旧版仍以对应版本说明为准。
2. 在路由器查找 `dmr-pi5` 的 IP，打开 `http://设备IP/` 创建独立 Web 管理员；可通过 `ssh pi-star@设备IP` 维护。有屏幕时确认浏览器自动打开 `/screen`。先不要填旧映像中的固定射频参数；使用自己的呼号、DMR ID、频率、色码和 BrandMeister Hotspot Security 密码。
3. 下载仓库中的 `scripts/inspect-device.py` 到新系统，在终端执行 `python3 -B inspect-device.py > device-report.json`。不需要 sudo。脚本只查询本地信息，不改配置、不执行服务启停或重启命令、不打开 modem 串口，不返回热点密码或 Tunnel token。它检查新镜像标记，拒绝在旧 Pi-Star 系统上继续执行。
4. 核对报告中的 Pi 5 型号、AArch64、两个 ARM64 核心程序及其哈希、根文件系统容量、面板服务、时区和 NTP 状态。DMR 尚未配置时 Host 未启动、远程组件尚未绑定时未启动，均是预期状态。`checks` 全部为真也不代表全部硬件已验收。
5. 分别验证 TS1 和 TS2 的真实双向语音、面板时隙对应关系、BER、通话结束和最近 20 次记录。VHF/UHF 的实际覆盖须结合这块板卡的型号与射频链路确认，不能只看网页允许填写的范围。
6. 实际检查七英寸屏幕的图像、触摸坐标和横竖屏；重启后确认仍自动打开面板。检查 PoE 供电及风扇转动、温度，不能只凭存在 cooling device 就认定风扇正常。
7. 按 [远程设置](remote-access.md) 绑定自己的账户，从外网检查匿名 Caller 与登录后设置权限；分别测试 Tailscale 和 Cloudflare 同时保留。DDNS 与桌面控制也需自己的提供商与账户。

回传 `device-report.json` 前可自行查看内容。只需要设备报告和具体失败现象，不需要提供 BrandMeister 密码、Web 密码或 Tunnel token。真实通话及屏幕测试结果单独记录；脚本不会自动宣布整机验收通过。