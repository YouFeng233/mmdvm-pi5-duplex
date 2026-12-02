# 2026-12-03 补充运行验证

## 模拟关机

[专项记录](validation/runtime-20261203/power-verification.json) 中 14 项服务检查全部通过，随后出现 `reboot: Power down`，QEMU 自行以退出码 0 结束，没有 kernel panic。

该测试使用独立镜像副本：设备树保留 BCM2835 电源管理节点，仅在测试副本中把 systemd 的 RuntimeWatchdogSec、RebootWatchdogSec、KExecWatchdogSec 设为 0。官方镜像在 `40-rpi-enable-watchdog.conf` 中分别启用 1 分钟与 2 分钟 watchdog；QEMU 10.0.13 的实现会在 reset-enable 写入时立即重置，而不等待 watchdog 时间。旧测试禁用了整个设备节点，失去了电源关闭路径。

生产镜像保持官方 watchdog 配置不变。这是 raspi4b 兼容性测试的修正，不能证明 Pi 5 的真实电源、PoE 或风扇行为。复现使用 `containers/Dockerfile.qemu-profiles`、`scripts/prepare-power-test-image.sh` 与现有 QEMU 测试脚本；测试设备树用 fdtput 把 `/soc/watchdog@7e100000/status` 恢复为 `okay`。

## Wayland 与 Chromium

使用实际 ARM64 的 labwc-pi、XDG 自动启动与 Chromium。无 GPU 的 QEMU 使用 headless/pixman compositor；第二轮增加测试专用 `--disable-gpu`。官方个人账户向导使用一次性测试夹具代替，真实向导和 LightDM 图形登录仍待实机验证。

[第一轮](validation/runtime-20261203/gui-attempt-01.json) 与[第二轮](validation/runtime-20261203/gui-attempt-02.json) 确认了 Wayland socket、800×480 输出与浏览器自动启动，但均未通过页面交互验收。第二轮诊断显示页面仍为 about:blank；日志中 Chromium 调用了 Secret Service 和 GNOME keyring SystemPrompter。仅关闭模拟 GPU 没有解决问题。

当前源码将专用 kiosk 设为 Guest 模式，使用 XDG_RUNTIME_DIR 下独立、权限 0700 的配置目录，并指定 `--password-store=basic`，避免新屏幕账户初始化密钥环。Chromium 定义 basic 为明文存储后端；这组参数限定在专用 Guest kiosk，普通桌面浏览器参数不变。Guest 具有独立的临时会话，不提供密码保存；退出时清除 cookies 和站点数据。[Chromium 存储文档](https://chromium.googlesource.com/chromium/src/+/refs/heads/main/docs/linux/password_storage.md)、[Chrome Guest 说明](https://support.google.com/chrome/answer/6130773?co=GENIE.Platform%3DDesktop&hl=en-GB)。

第三轮正在实际验证新启动器、渲染、sandbox、管理员创建与登录、配置保存、时区、退出登录，以及已登录浏览器被终止后自动恢复且不保留会话。当前不能将这些项目记为通过；修复也尚未写入 Preview 2 的下载镜像。

## 实机证据

[`scripts/inspect-device.py`](../scripts/inspect-device.py) 只执行本地状态查询，检查新镜像标记，拒绝在旧系统中继续。它报告 Pi 型号、内核、内存、核心 ELF/哈希、服务、时间、风扇 cooling 状态与输入设备，不打开 modem 串口，不返回账号密码。它不会自动宣布整机验收通过。实际步骤见[首次实机测试](first-hardware-test.md)。
