# Preview 13 development

状态：开发预览版已公开发布：[Preview 13](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.13-dev)。

本版增加独立应用更新器、签名发布索引和管理页 `/settings/updates`。镜像应用与正式签名包的 297 个文件逐字节一致，出厂预置公开信任密钥和最低序号。下载验证 HTTPS、签名、版本序号与摘要；更新前保留私有配置与 Web 管理员，健康检查失败可恢复原程序。更新时短暂重启网页、控制与 OLED 服务，会清除登录会话，需要重新登录；管理员账户和保存的设置保留。

Preview12 及更早镜像未包含本版完整独立更新运行时和出厂信任配置，首次使用本版请重新烧录。之后可通过更新页面获取新的应用包。本轮更新仅覆盖应用；内核、系统包、原生无线核心和板卡 MCU 不包含在应用包里。完整系统变更通过镜像版本交付。

- 实际 ARM64 镜像内 211 项应用测试全部通过，无跳过；30 项出厂检查通过。
- 成品副本完整冷启动与签名索引更新链 167 项检查通过，正常关机；没有用源码覆盖成品应用。实际测试本地 HTTPS、默认 CA 校验、坏签名/过期索引拒绝、应用安装、健康失败回滚及进程退出后的恢复。重复检查已安装序号只读取索引，不再下载应用包。
- 2026-12-08 16:35 UTC 刷新所有配置的稳定软件源，8 个包升级，1,665 包无剩余升级、无 held，依赖和 dpkg 审计通过。Pi5 内核仍为 `6.18.65+rpt-rpi-2712`；两个 DMR 核心提交与本次查询的上游 HEAD 一致。
- 原始镜像 12GiB，压缩文件 1,664,987,188 字节，XZ 完整校验和完整解压 SHA256 比对通过。

压缩镜像 SHA256：`0853ca3cbbc7b1feb803c4149ff8fd36e71b3710ea01522cbe72ca9e24ccab1a`。

原始镜像 SHA256：`28268461c55428ec18f00c7a271dde53c59c845f057d09b566f8808a5b23ba16`。

构建源码为 `b57cb13bf930e41410d7278708ae0b0f5d2cc4cbf036b0b9da1c2704e7ab36e3`。应用签名包版本 `0.1.0-preview.13-dev`、序号 `1`；公钥 ID 为 `e38cd8eccd2912560b259bc4f6bacf4ee92780d1fdf66bf73e7a53746ef48dab`。应用包摘要为 `1872b4f98e251f2f57de472d312986638e99221beb6602253b0e5b9a0f5d9535`。私钥不在镜像、源码或发布附件里。文本源码允许 Git/Windows 的 CRLF/LF 差异，安装内容始终取签名包原始字节，见[重建说明](rebuild-image.md#preview13签名应用与镜像内容一致)。

## 已知问题与后续修复

长期运行时若当前Host调用找不到连接日志，旧诊断会误报通信未打开，并可能把活动Caller提前标为中断。[诊断未知态修复](validation/diagnostics-evidence-unknown/README.md)已进入main并热修复现场9-dev；已发布Preview13附件尚未包含；现已提供[Preview14应用更新](preview-14.md)，Preview13用户可从更新页安装修复。没有日志证据应报告未知，不能据BM已连接或服务运行就认定射频正常。

## 烧录和首次使用

下载 `MMDVM-Pi5-DMR-Desktop-v0.1.0-preview.13-dev.img.xz`，核对 SHA256。用 Rufus 选择 TF 卡和镜像；若无法直接选择 XZ，先解压成 `.img` 再写入。12GiB 镜像可写入 32GB TF 卡；刷写会覆盖卡内内容。

系统账户为 `pi-star`，密码 `raspberry`。不需要显示器或创建系统账户；接有线网络后从路由器查询地址，浏览器首次访问引导创建独立 Web 管理员。SSH 主机密钥在首启生成，重刷后会变化。

向导填写自己的呼号、DMR ID、ESSID、BrandMeister 服务器与热点安全密码、收发频率和色码；密码使用 BrandMeister Hotspot Security 密码。Wi-Fi 地区手动选择；有线网络可跳过 Wi-Fi。确认双工板通信和 BM 状态后，再配置 TG 并测试 TS1/TS2 双向语音。管理员页面可配置白名单、风扇、OLED 类型/尺寸与防烧屏微移。系统已安装可共存的 Tailscale / Cloudflare 组件，目前通过 SSH 配置，需要用户自己的账户、域名和认证；尚无对应的 Web 配置页。

电脑页面 `/dashboard`，七英寸状态页 `/screen`，管理 `/settings`，应用更新 `/settings/updates`。屏幕用户自动启动浏览器打开 `/screen`；浏览器崩溃会重新启动。

![800×480 屏幕页面](validation/preview-13/preview13-caller-800x480.png)

这是无 RF 的空闲界面截图，不代表通联字段或实体屏幕验收。本版成品的[合成 Caller/白名单链路](validation/preview-13/caller-pipeline-arm64.json)已通过12组上行与4组下行，覆盖真实MQTT、资料库、公共HTTP状态、国旗资源与OLED软件渲染；[执行来源](validation/preview-13/caller-pipeline-provenance.json)确认297个应用文件和两个核心摘要均匹配成品。不是活动Caller浏览器DOM或实体I²C验证。本版保留先前实验加密核心能力，出厂关闭、没有预设密钥；手台加密互通与加密上行解密未验证，后者尚未实现。完整新镜像仍需实际重刷后的 BI7JTA 双向语音/白名单、OLED 实屏和七英寸 HDMI/DSI/触摸检查；模拟器不证明物理断电恢复。当前现场 Pi 没有被刷写或替换原生核心。

记录：[工厂构建](validation/preview-13/factory-build.json)、[镜像内测试](validation/preview-13/rootfs-tests.log)、[冷启动](validation/preview-13/gui-cold-boot-verification.json)、[测试来源](validation/preview-13/gui-run-provenance.json)、[压缩](validation/preview-13/packaging-verification.json)、[精确传输](validation/preview-13/transport-verification.json)。

[GitHub 独立组装任务](https://github.com/YouFeng233/mmdvm-pi5-duplex/actions/runs/48117897994)成功；重组原始摘要及压缩摘要与本地已测试镜像完全相同。签名更新索引已启用。29个附件的大小和服务端摘要、28个小附件匿名完整下载、大镜像匿名头尾范围均核对通过，见[公开核验](validation/preview-13/public-release-verification.json)。实际Pi5在临时根目录读取公共索引并核验正式公钥成功，配置、程序和五个服务均未变化；这不是把现机升级到本版，见[临时公网索引检查](validation/preview-13/public-index-pi-verification.json)。

补充：[更新中断后整机重启](validation/preview-13/reboot/README.md)180项通过，使用 `directsync` 在未提交更新检查点强停整个隔离虚拟机，再以同盘重启；保留管理员凭据、设置和版本记录。未覆盖成品应用，第二次正常关机；不是实体TF断电证明。

补充：[活动Caller实际Chromium呈现](validation/preview-13/caller-browser/README.md)129项流程检查通过，其中15项新断言验证双时隙、中英文、国旗、筛选和稳定灰色卡片。使用合成API响应，未覆盖成品应用；不是新的真实RF/MQTT链路证明。
