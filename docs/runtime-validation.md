# 2026-12-03 补充运行验证

## 模拟关机

[专项记录](validation/runtime-20261203/power-verification.json) 中 14 项服务检查全部通过，随后出现 `reboot: Power down`，QEMU 自行以退出码 0 结束，没有 kernel panic。

该测试使用独立镜像副本：设备树保留 BCM2835 电源管理节点，仅在测试副本中把 systemd 的 RuntimeWatchdogSec、RebootWatchdogSec、KExecWatchdogSec 设为 0。官方镜像在 `40-rpi-enable-watchdog.conf` 中分别启用 1 分钟与 2 分钟 watchdog；QEMU 10.0.13 的实现会在 reset-enable 写入时立即重置，而不等待 watchdog 时间。旧测试禁用了整个设备节点，失去了电源关闭路径。

生产镜像保持官方 watchdog 配置不变。这是 raspi4b 兼容性测试的修正，不能证明 Pi 5 的真实电源、PoE 或风扇行为。复现使用 `containers/Dockerfile.qemu-profiles`、`scripts/prepare-power-test-image.sh` 与现有 QEMU 测试脚本；测试设备树用 fdtput 把 `/soc/watchdog@7e100000/status` 恢复为 `okay`。

## Wayland 与 Chromium

使用实际 ARM64 的 labwc-pi、XDG 自动启动与 Chromium。无 GPU 的 QEMU 使用 headless/pixman compositor；第二轮增加测试专用 `--disable-gpu`。官方个人账户向导使用一次性测试夹具代替，真实向导和 LightDM 图形登录仍待实机验证。

[第一轮](validation/runtime-20261203/gui-attempt-01.json) 与[第二轮](validation/runtime-20261203/gui-attempt-02.json) 确认了 Wayland socket、800×480 输出与浏览器自动启动，但均未通过页面交互验收。第二轮诊断显示页面仍为 about:blank；日志中 Chromium 调用了 Secret Service 和 GNOME keyring SystemPrompter。仅关闭模拟 GPU 没有解决问题。

当前源码将专用 kiosk 设为 Guest 模式，使用 XDG_RUNTIME_DIR 下独立、权限 0700 的配置目录，并指定 `--password-store=basic`，避免新屏幕账户初始化密钥环。Chromium 定义 basic 为明文存储后端；这组参数限定在专用 Guest kiosk，普通桌面浏览器参数不变。Guest 具有独立的临时会话，不提供密码保存；退出时清除 cookies 和站点数据。[Chromium 存储文档](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/docs/linux/password_storage.md)、[Chrome Guest 说明](https://support.google.com/chrome/answer/6130773?co=GENIE.Platform%3DDesktop&hl=en-GB)。

[第三轮](validation/runtime-20261203/gui-attempt-03.json) 使用 Guest/basic 参数后，首次页面仍可能停在 about:blank，因此这组参数本身不足以修复启动。随后在同一模拟桌面中进行诊断导航，确认了实际页面渲染、管理员登录、受保护配置保存、时区切换及退出登录。配置使用独立 PTY 串口夹具、禁用 DMR 网络，没有接触物理 UART 或射频。[配置验证](validation/runtime-20261203/browser-settings-phase.json)、[渲染截图](validation/runtime-20261203/manual-navigation-desktop.png)。这些分阶段记录不代表冷启动 GUI 验收通过。

新启动器通过仅在父子进程间存在的私有管道打开本地页面，确认实际 DOM 已完成首次数据渲染；超时或页面崩溃后重启。生产启动器不监听调试 TCP 端口。实现按 Chromium 的 [DevTools 管道协议](https://chromium.googlesource.com/chromium/src/+/HEAD/content/public/browser/devtools_agent_host.h) 使用 fd 3/4 与 NUL 分隔 JSON；额外调试端口仅存在于一次性模拟测试副本。25 项 ARM64 用户态自动测试通过，包含实际子进程管道、分段消息、未就绪恢复、页面崩溃恢复、健康页面保持、单实例及退出清理。[实际 ARM64 Chromium 管道验证](validation/runtime-20261203/private-pipe-verification.json) 已通过：在现有 Wayland 会话内使用全新 Guest 配置，启动后约 7.2 秒确认实际 DOM 完成数据渲染。测试脚本未导航页面；生产启动器通过私有管道导航。该分阶段记录不代表冷启动验收。随后从独立测试镜像副本冷启动，完成了 [27 项图形交互检查](validation/runtime-20261203/gui-cold-boot-verification.json)：主页渲染、800×480 尺寸、无页面溢出、ARM64 ELF、非 root 用户与 renderer sandbox、登录、实际设置保存、时区、退出、主动终止浏览器后自动恢复且管理登录清除。测试没有手动导航页面；生产启动器自行打开。模拟器正常 power down，退出码 0，没有 kernel panic。[实际截图](validation/runtime-20261203/preview-3-caller-800x480.png)。仍使用官方向导替代夹具和模拟显示，不等于实机向导、LightDM 或 Pi 5 GPU 验证。之前尝试从 console 日志判断就绪未能用于实际 Chromium，已弃用，旧记录不能作为当前实现通过的证据。

这些修改已写入独立 [Preview 3 发布镜像](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.3)，13 个附件的大小与服务器 SHA-256 全部核对，匿名镜像下载 HEAD 200；[核验记录](validation/runtime-20261203/preview-3-public-release-verification.json)。云端重建后的原始与压缩镜像哈希均与本机被测文件一致。Preview 2 的下载文件不含这些修复。新增默认关闭未使用 RPC/NFS 服务，并更新 NTP 本地时间下限文件，未修改生产镜像官方 watchdog，也未把真实 NTP 同步记为通过。

## 实机证据

[`scripts/inspect-device.py`](../scripts/inspect-device.py) 只执行本地状态查询，检查新镜像标记，拒绝在旧系统中继续。它报告 Pi 型号、内核、内存、核心 ELF/哈希、服务、时间、风扇 cooling 状态与输入设备，不打开 modem 串口，不返回账号密码。它不会自动宣布整机验收通过。实际步骤见[首次实机测试](first-hardware-test.md)。

## Preview 5：无显示器安装与经典页面

31 项镜像内 ARM64 应用测试、18 项出厂状态检查、41 项完整模拟桌面冷启动检查全部通过，模拟器正常关机。验证覆盖预设账户的真实 SSH 密码登录（严格校验测试主机密钥）、局域网 Nginx 代理、首次网页引导、独立 Web 管理员、系统密码不被网页设置改动、字体加载、页面切换、配置保存、时区与浏览器崩溃恢复。详见 [冷启动记录](validation/preview-5/gui-cold-boot-verification.json)。

此版本直接使用生产预设账户，未替换系统账户向导。测试仍使用 raspi4b、无 GPU Wayland/pixman、测试专用 Chromium 参数和 PTY；无外部网络或真实 modem。Pi 5 原生启动、首次扩容、LightDM、UART、射频、PoE / 风扇、实体屏和真实远程账户连通仍待实机验收。

[七英寸页面截图](validation/preview-5/preview-5-caller-800x480.png)、[首次 Web 管理员引导截图](validation/preview-5/preview-5-first-visit-account-guide.png)。公开镜像没有 Web 账户、DMR 设置、RadioID 目录或共享 SSH 私钥；SSH 主机密钥首次启动时生成，系统账户按用户要求预设。

## Preview 6：全量系统更新

31 项镜像内 ARM64 应用测试、18 项出厂检查、45 项完整模拟冷启动检查全部通过，模拟器正常关机。使用候选启动分区的内核和 initramfs，确认运行内核、配套模块、DMR 核心及更新后的 Tailscale / Cloudflared 可执行；SSH 密码登录、独立网页管理员、配置保存、字体与浏览器崩溃恢复继续通过。[冷启动记录](validation/preview-6/gui-cold-boot-verification.json)、[升级清单](validation/preview-6/upgrade-verification.json)。

1,660 个已安装包完成正式软件源候选核对，实际更新 19 个包，剩余升级和 held 包均为 0。内核 6.18.65 与 raspi-firmware 已是该次查询的官方稳定候选，版本号保持不变。两套 DMR 上游固定提交也已核对为当时默认分支最新提交。模拟器使用候选内核，生产启动分区及 DTB 未为模拟器修改；Pi 5、真实网络账户和射频 / 实体屏仍需实机验收。


## Preview 9：发布后补充白名单完整转发验证

使用与公开 Preview 9 哈希一致的 ARM64 Host e7757d2 和 Gateway dba831c，在仅有 loopback 的隔离容器运行真实双工串口协议与认证假主服务器。12 组射频来源/时隙/开关对照、4 组网络下行、未授权待机唤醒拒绝及关闭后的同 ID 唤醒通过。网络下行来源不受 RF 白名单误拦；虚拟板输出 LC 解码核对来源和目标，不向上游反射。

[结果](validation/preview-9/rf-forwarding-arm64.json)、[复现方法与范围](rf-whitelist-forwarding-test.md)。本轮只补测试和证据，未替换已发布镜像、未热更新现机核心，也不替代真实手台上行/语音音质/实体双工板验收。


## Preview 9：真实核心来话显示链路

[ARM64 报告](validation/preview-9/caller-pipeline-arm64.json)与[复现说明](caller-pipeline-test.md)：真实核心经 MQTT、生产身份 SQLite 查询及生产 HTTP 状态接口，再交给生产 OLED 渲染器。两种白名单状态合计 32 条核心 DMR 事件；未知资料保留数字 ID，射频拒绝不冒充活动 Caller。TS1/TG91 与 TS2/TG46001 同时活动，结束一个时隙不结束另一个；生成的 128×64 画面已查看。

本轮身份/IP/温度为明确标注的合成夹具，无实体 I²C、真实射频或浏览器 DOM 声明；实际 GUI 和实机证据仍各自独立。未修改已发布镜像、标签或现机核心。
