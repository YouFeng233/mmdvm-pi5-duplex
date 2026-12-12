# DMR Desk 开发交接

**2026-12-12 · Raspberry Pi 5 / BI7JTA 双工板 / BrandMeister · 仅 DMR**

代码基线 [`54b3f73`](https://github.com/YouFeng233/mmdvm-pi5-duplex/commit/54b3f7373b9de84edf6c2fa8de4c643ce1eb05f2445fdd5a9a5a1041ae0b71d6) · 渠道索引 [`dd3ac1c`](https://github.com/YouFeng233/mmdvm-pi5-duplex/commit/dd3ac1c12883c2360bf1635aae33e32cbe7b877bedf252c53a2785a73c682e30) · [实机与发布核对数据](validation/dev10-baseline.json)

**接手结论**　现役 Pi 5 已运行 dev.10，用户认可登录后显示的管理菜单和手机布局。监控、电源、本地录音和可选 NFS 已完成[约定范围的验收](validation/goal-acceptance-status.md)。建议先检查两条渠道的索引时效，再用备用卡验证能否复现现役能力。现役卡的出厂镜像来源尚未确认，先保留这张卡继续服务。

## 1. 先分清镜像、应用和更新器

| 层次 | 交接时的状态 | 接手时怎么判断 |
| --- | --- | --- |
| 整卡镜像 | [v0.1.0](v0.1.0.md)，Raspberry Pi OS 桌面 ARM64，随附应用序号 3 | 新卡用 `.img.xz`，建议 32 GB 或更大。正式版应用另行更新 |
| 正式应用 | [v0.1.1](v0.1.1.md)，序号 **4**，GitHub Latest | 对应 [stable.json](../updates/stable.json)，新镜像默认订阅 `stable` |
| 开发应用 | [v0.1.2-dev.10](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.2-dev.10)，序号 **13** | 对应 [preview.json](../updates/preview.json)，网页使用签名 `application.zip` |
| 现役设备 | Pi 5，4 GB，32 GB TF 卡，Debian 13，`aarch64`，内核 `6.18.65+rpt-rpi-2712` | 已装 **dev.10**，应用序号下限 **13**，订阅仍为 **stable**。旧正式包不会覆盖它 |
| 独立更新器 | [冻结运行时 dev.5](validation/runtime-system-coordinator-live-installed.md)，独立序号 **2** | 普通应用更新不会替换它。应用包要求更新协议 2，录音组件另查维护能力 |

**有期限的工作**　按本次验签的公开索引，Stable 于 **2027-01-09 07:29:14**、Preview 于 **2027-01-11 20:58:09** 到期（珀斯时间，UTC+8）。到期后设备会拒绝该在线索引，已装应用可继续运行。届时先核对设备时间和最新渠道文件，再安排索引签发与验签。不要通过放宽时间或序号校验解决。[离线检查命令](software-updates.md) · [校验逻辑](../dashboard/dmr_dashboard/release_index.py)

**容易混淆的数字**　签名应用清单的 `minimum_updater_schema=2`、运行时发布序号 2、系统维护状态格式 2 含义各异。现役更新器的 `recording_maintenance_schema=1`，系统录音维护接口也为 1。[录音安装器](../dashboard/dmr_dashboard/recording_component.py)还会检查运行时完整性。判断能否安装录音组件时，需同时检查这两项接口。

## 2. 研究结论与产品取舍

| 研究来源 | 对当前设计的影响 |
| --- | --- |
| [BI7JTA J-STAR 镜像](dmr-development.md) | Bookworm 样本中 Host 为 32 位 ARM。沿用 UART 双工和本机 UDP 对接方式，基于[锁定的上游源码](../upstream.lock.json)重建 ARM64 Host 与 Gateway。P25 等其他制式暂不投入开发 |
| [Pi-Star OS Beta](pistar-beta-reference.md) | 隔离样本为 Alpine、armhf。借鉴首次引导、设置分组和字段提示。保留树莓派桌面、无屏启动、独立 Web 管理员，便于后续接七英寸屏 |
| [旧面板实际来话](classic-theme.md) | 深灰表头、灰底、蓝色大呼号、交替灰色历史行。只让小状态格和时长格显色，NET 红、RF 绿。通话结束保留上次呼号，避免整卡闪烁 |
| [现场接入排查](live-update-20261207.md) | 早期已修复双工板兼容字段和 Gateway 缺失 `[Info]` 上报问题。主站延迟、认证、板卡初始化及实际收发要分开看。缺少握手日志显示[未知](validation/diagnostics-evidence-unknown/README.md)，避免误清来话 |
| [录音旁路](recording-development.md) | 在 Host 与 Gateway 之间的本机回环链路采集，按每次按键通话（PTT）分段，不占用板卡串口。只接收获授权且可证明为明文的段落，保留真实 TG，不解密 |

**链路**　手台 ↔ 双工板 ↔ UART ↔ MMDVM-Host ↔ 本机 UDP ↔ DMRGateway ↔ BrandMeister。来话面板依靠 MQTT 事件和本地联系人资料。主站已认证、网页显示本地 RF、对端听到语音分别代表不同阶段。

关于通话保持时间，[Host 配置样例](../config/Host.ini.example)列出 `CallHang=3` 和 `TXHang=4`。这两个值只来自模板。若继续做网页配置，先核对当前 Host 版本、生成的配置和实机生效值。

## 3. 已确认的交互约定

- **首次使用**　无屏有线启动后在浏览器创建 Web 管理员，`/setup` 独立引导。无线地区手选，主站可选并显示缓存延迟。热点密码保存后不回显，留空保留。首次成功保存后后台检查 RadioID，资料未满三天时跳过，失败保留旧库。[首次联系人](first-setup-contacts.md)
- **观看与回放**　`/dashboard` 供普通浏览器，`/screen` 供开机全屏。两者保留双时隙、最近 20 次通话、粗体和中英文。国家来自登记资料，未知时保留数字 ID。录音回放字号紧凑，显示呼号、姓名或别名与 ID。[显示入口](display-views.md)
- **管理页头**　未登录只显示仪表盘和语言选择，服务器不发送六个管理入口。登录后可从通话记录直接切换到其他管理页。监控另开标签页。手机窄屏两行，每行三个。直接访问子页可登录后返回，退出和后退不得恢复旧菜单。管理接口仍逐次验权。[导航验收](admin-navigation.md)
- **小屏与散热**　OLED 预设标明尺寸、驱动和分辨率，默认每 30 秒微移 1 像素。现有 SH1106 128×64 配置已看到正常信息，风扇已确认可提速。其他驱动、PoE 叠装、七英寸 HDMI / DSI 与触摸需要实物逐项验证。[硬件记录](requirements.md)

| 管理入口 | 路径 | 相关功能 |
| --- | --- | --- |
| 管理设置 | `/settings` | 登录、退出、设备与网络设置 |
| 通话记录 | `/recordings` | 录音筛选与回放 |
| 录音设置 | `/settings/recording` | 组呼授权、容量、保留期、NFS |
| 系统监控 | `/monitor/` | 本机 Netdata，复用管理员会话 |
| 软件更新 | `/settings/updates` | 查看平台、在线获取或上传签名包、系统维护 |
| 电源管理 | `/settings/power` | 空闲检查、整机重启确认、恢复状态 |

## 4. 版本演进与证据

| 阶段 | 关键成果 | 从哪里继续查 |
| --- | --- | --- |
| Preview → v0.1.0 | 桌面、双工、Caller、无屏向导、板卡诊断、签名更新和整卡发行。旧 Preview 9 / 13 / 14 升级路径有协议限制 | [镜像复现](rebuild-image.md) · [正式镜像核验](validation/v0.1.0/public-release-verification.json) |
| v0.1.1 | 首次配置触发联系人更新，七英寸显示加粗。旧设备的定时器和维护组件需另查 | [修复范围](v0.1.1.md) |
| dev.2 / dev.3 | Netdata 复用管理员会话，重启整机加入空闲检查、二次确认和启动恢复判断 | [监控](netdata.md) · [电源](power-management.md) |
| 独立运行时 dev.4 / dev.5 | 先引入录音维护，再补系统更新与录音协调。运行时有独立签名和序号 | [首次迁移](validation/runtime-migration-live.md) · [第二次迁移](validation/runtime-system-coordinator-live-installed.md) |
| dev.6 / dev.7 / dev.8 | 配套解码器和录音组件，明确授权全组呼，紧凑回放及联系人。dev.6 的序号 8 候选缺原生组件被拒，序号 9 完整包通过 | [组件](validation/recording-app-dev6-live.md) · [组呼](validation/all-talkgroups-pi-live.md) · [回放](validation/recording-contacts-pi-live.md) |
| dev.9 / dev.10 | 共用管理页头，随后改成登录后才渲染，支持跨标签页同步、过期和历史返回 | [实机与浏览器核验](admin-navigation.md) |

### 现场已经确认

- **通话与录音**　两个时隙均有 NET 实际回放，用户确认网络录音清晰、TS2 上行和录音正常。两段 TS2 RF 组呼分别为 2.52 秒、1.80 秒，WAV 与索引一致。用户提供的机型为 XiR E8268i，旧计划中出现过 E8628i，日志无法识别这两次实际使用的手台。[现场记录](validation/recording-pi-paired.md)
- **录音策略**　TS1 / TS2 × RF / NET 共四条全组呼授权。仅覆盖本机收到且能验证为明文的组呼，不会订阅新组或扩展到私呼。额度 256,000,000 字节，保留 7 天，低空间阈值 256 MiB，NFS 关闭。已观察到容量清理同步移除索引和文件。新装默认关闭采集、授权为空。50 GB 是可配置上限。[操作与回退](recording-operations.md)
- **监控与负载**　CPU、内存、磁盘 I/O、根分区空间、温度及风扇转速均有实测数据。[录音进程](validation/recording-component-pi-live.md)的半核和 24 任务上限已生效，当时内核未启用 memory 控制器，内存硬限额未生效。[指标与清理](validation/pi-natural-quota-and-monitor.md) · [早期性能短测](pi5-performance-20261207.md)
- **热更新**　dev.10 的 365 个签名文件均匹配。更新前后整机启动标识、Host、Gateway、Netdata 实例、账号及录音配置保持。此次交接只读复核七项服务均运行，录音和采集就绪。五个管理页均已实测匿名响应，登录与退出使用隔离测试账号验证，手机采用 390 像素视口模拟。

### 还不能下的结论

- **TS1 暂按正常使用。**用户因频道繁忙免做本轮手台实发。一次 15 分钟观察中，24 条发送队列溢出告警集中在同一通话结束附近，无法推算丢失了多少语音或归因于录音。同机隔离对照中录音关闭、开启两组分别匹配 720/720 个语音突发，开启后录音进程平均增加约 2.93 个百分点的单核占用。[对照方法](validation/recording-pi-paired.md)
- [NFS 断线补传](nfs-kernel-validation.md)、[跨启动恢复](nfs-reboot-validation.md)、[维护失败恢复](recording-maintenance.md)有隔离环境证据。现役未接真实 NAS，未做硬断电、填满卡或整机重启试验。未确认归档的文件需保留。
- [射频隐私](rf-privacy-admin.md)默认关闭，实验范围为下行和本地重复，未提供加密手台上行反向解密。三种手台互通、实体白名单边界仍待单独确认。[远程接入](remote-access.md)预留 Tailscale 和 Cloudflare Tunnel 共存，实际绑定与外网可用性另验。Pi 4、香蕉派尚未纳入已验证平台。

## 5. 按功能定位源码与测试

下表中的程序位于 [dashboard/dmr_dashboard](../dashboard/dmr_dashboard/)。测试分布在 [dashboard/tests](../dashboard/tests/) 和 [tests](../tests/)。先查业务代码，再查部署单元或打包脚本是否也要改。

| 要改的功能 | 主要代码 | 优先回归 |
| --- | --- | --- |
| 会话与导航 | `server.py`、`auth.py`、`static/admin-header.html`、`static/admin-nav.html`、`static/admin-session.js` | `test_http`、`test_auth`、`test_i18n_build` |
| 首次配置、主站、Wi-Fi | `settings.py`、`control.py`、`masters.py`、`wifi.py`、`static/settings.js` | `test_settings`、`test_masters`、`test_wifi` |
| Caller、联系人与诊断 | `mqtt.py`、`state.py`、`identities.py`、`update_ids.py`、`diagnostics.py` | `test_state`、`test_initial_contacts`、`test_diagnostics` |
| 外接屏、OLED、风扇 | `kiosk.py`、`static/screen.css`、`oled.py`、`fan.py` | `test_kiosk`、`test_oled`、`test_fan` |
| 录音与归档 | `recording_capture.py`、`recording_segments.py`、`recording_store.py`、`recording_web.py`、`recording_nfs.py` | `test_recording_pipeline`、`test_recording_all_talkgroups`、`test_recording_capacity`、`test_recording_nfs` |
| 监控与重启 | `monitor_proxy.py`、`power.py`、`maintenance.py` | `test_monitor_proxy`、`test_power`、`test_recording_power` |
| 更新与回退 | `device_profile.py`、`release_index.py`、`update_bundle.py`、`update_worker.py`、`app_transaction.py`、`system_updates.py` | `test_update_center`、`test_app_transaction`、`test_runtime_migrate`、`test_recording_system_updates` |

核心构建从 [build-dmr.py](../scripts/build-dmr.py) 和 [patches](../patches/) 开始。解码器与安装器见[录音打包](recording-packaging.md)。冻结运行时见 [runtime_migrate.py](../scripts/runtime_migrate.py) 与[迁移说明](runtime-migration.md)。

在具备项目依赖的 Linux ARM64 环境，从仓库根目录执行下面这组定向回归。交接时在断网、项目只读挂载的 ARM64 容器中复跑，**40 项通过**。该命令不覆盖硬件、完整镜像及全部更新事务。

```sh
PYTHONPATH=dashboard:dashboard/tests:tests python3 -B -m unittest \
  test_http test_recording_admin_http test_monitor_proxy \
  test_i18n_build test_recording_http
```

## 6. 部署与发布检查

1. 在 `/settings/updates` 核对机型、硬件修订、架构、Debian 大版本和已安装版本。另查更新器与可选组件是否具备对应能力。没有证据的镜像来源和板卡版本保留未知。
2. 网页在线获取或上传签名 ZIP 后，验签暂存和确认安装分开。普通应用包不自动安装所有可选系统服务，也不刷写板载 MCU。系统维护仅限同一 Debian 大版本，跨大版本用新卡重建。[网页更新](software-updates.md)
3. 维护前核对通话、录音写入、归档和任务状态。只有维护器支持且原生核心摘要一致时，才可预期 Host / Gateway 保持运行。更换核心需安排收发中断。维护后核对序号、摘要、服务实例、配置、采集就绪和待恢复任务。
4. 先核对[签名身份与序号](release-signing.md)，再发布附件，重新下载校验后更新对应索引。开发预发布保留正式 Latest。应用安装失败由事务恢复，已提交版本需要退回旧代码时发布新的递增序号兼容包，保留信任和序号记录。系统包维护没有整机回退保证。

## 7. 下一轮建议与完成条件

以下按交接时的风险排序，尚未安排执行。优先复用已有测试和证据，避免影响现役热点。

| 顺序 | 工作 | 什么结果算完成 |
| --- | --- | --- |
| 1 | 查两条渠道的索引时效 | 在到期前核对签发计划。分别验证签名、有效期、渠道、包摘要及低序号拒绝，确认在线检查可用 |
| 2 | 用备用卡或隔离镜像验证全新安装 | 从公开 v0.1.0 起步，记录运行时迁移、签名应用、Netdata、电源守卫与录音组件的依赖顺序，列明 Web 和独立工具各自能完成的步骤。验证无屏引导、联系人、默认不录音、重启恢复 |
| 3 | 定位 TS1 队列告警 | 先被动比对结束事件、网络丢包、队列与录音负载，再在隔离环境区分语音帧和结束帧，做同负载开关对照。保留 TS1 免实发决定 |
| 4 | 固化导航浏览器回归 | 中英文、桌面和 390 像素视口覆盖直达、过期、跨标签退出和后退。访客 0 个管理入口，登录后 6 个，五个共用页头页面各有唯一当前项 |
| 5 | 有对应设备后补实物验证 | 分开记录 HDMI / DSI 触控、其他 OLED、真实 NAS 断线恢复、整机重启与供电边界。隔离结果保留原适用范围 |

**后续维护**　新进展请记录日期、提交、渠道、序号、设备或模拟环境、实际结果和仍缺的证据。公开记录只保留去标识数据。真实音频、联系人清单、设备配置、会话及私钥留在本地。需要查最初的镜像目录和研究计划时，可回看 [12 月 2–3 日原始交接](https://github.com/YouFeng233/mmdvm-pi5-duplex/blob/dd3ac1c12883c2360bf1635aae33e32cbe7b877bedf252c53a2785a73c682e30/docs/CODEX_HANDOFF.md)。
