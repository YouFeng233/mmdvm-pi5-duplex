# 验收状态：监控、电源、本地录音与NFS

**完整目标尚未完成。** 最新只读复核现役0.1.2-dev.8、录音ready且capture_ready；应用序号11、独立运行时序号2。所有组呼授权已由用户明确允许，TS1/TS2 × RF/NET四条组呼通配已启用；私呼不隐式纳入，不解密。NFS关闭，现役卡是否来自v0.1.0镜像未确认。

| 原始要求 | 直接证据及范围 | 仍缺或受限 |
| --- | --- | --- |
| Pi Netdata、本地认证、v3时间与字体 | [Netdata](../netdata.md)早期实际Pi验收：CPU点、推进时间窗、字体及视觉、掉线503隔离 | dev.8已复验登录访问、真实CPU图表和时间05:11:52→05:12:00；本轮未重测字体网络请求，Mac结果不替代Pi |
| 管理员二次确认整机重启、忙时等待、启动后恢复 | [电源守卫](../power-management.md)、[隔离内核与NFS队列组合](../nfs-reboot-validation.md) | 现役未重启；先前只读准入因缺板卡日志证据拒绝，非当前板卡故障结论 |
| AMBE+2变可播放WAV | [Pi解码](recording-pi-decoder-preflight.md)、[真实网络WAV](real-recording-rpc-pi.md)、[实际浏览器](recording-contacts-pi-live.md) | 用户已试听确认网络下行清晰；E8628i RF语音未验 |
| 每PTT分段、两时隙、方向/ID/TG、去重、不解密 | [链路与隔离测试](../recording-development.md)，实际双时隙NET文件 | E8628i厂商头、RF/PTT仍需实测，用户已推迟发射测试 |
| 网页筛选、回放、空间与归档状态 | 实际管理员列表、紧凑联系人显示、TS1/TS2 NET播放至结尾无错误；时隙与TG组合筛选50行匹配 | 时间筛选13行匹配；点击进度条定位成功，未验连续拖动或RF回放；不把NET当RF |
| 50GB逻辑上限、7天或关闭按天、低空间暂停、只清理完成文件 | [隔离存储验证](../recording-development.md)，现役256MB额度附近自然观察 | [后续90秒自然观察](pi-natural-quota-and-monitor.md)已见未过期最旧样本索引/目录同步消失；未强制实机过期或低空间场景，不填满32GB卡 |
| 可选NFS、原子WAV+JSON、断线补传及跨启动队列 | [真实隔离NFS](../nfs-kernel-validation.md)、[重启组合](../nfs-reboot-validation.md) | 现役NFS关闭，没有接入真实NAS或清理NAS |
| 录音前后资源及转发丢帧 | [Pi基线](recording-component-pi-live.md)、[短时启用采样](real-recording-rpc-pi.md) | 匹配E8628i真实RF启用前后比较仍缺；捕获零丢包不等于RF零丢帧 |

## 当前边界

2026-12-12用户确认网络下行录音清晰，并要求发射测试以后再做。保留该待验项，不因此暂停或宣布整个目标完成。网页版本更新功能按用户要求最后验收；stable/dev定义不变，不改写已发布v0.1.0镜像。dev.8签名热更新、公开开发版及索引后续均已完成，详见下节；公开发布不代替RF验收。

先前电源检查available=true、can_prepare=false，modem.open未知：同一Host实例的有界日志没有初始化匹配，只能说明缺少保留证据，原因未确认。没有绕过保护、准备重启、改日志或重启无线服务。隔离重启结果不冒称现役重启结果。

实际CPU半核配额和24任务上限生效；当前启动缺memory控制器，96/128MiB仅配置，内存硬限额未生效。没有改启动参数。配置、启停、回退方法见阶段文档。语音转文字、云端上传、短信、Radio Check及GPS均不在本轮范围。

[机器可读核对表](recording-fixtures/goal-acceptance-status.json)与[最新回放验证](recording-contacts-pi-live.md)不含现场身份、音频、截图、账户或会话凭据。早期文档中的“未授权、采集关闭、尚需登录”属于历史，不能当作现状。

## 当前更新页检查

实际管理员页面显示Pi5/ARM64、Debian13、内核6.18.65+rpt-rpi-2712、应用dev.8及已完成安装，提供在线获取和本地签名ZIP上传、独立安装与系统维护入口。没有点击安装、系统更新或重启。

后续已[公开发布dev.8并推进preview索引](dev8-public-release.md)：7个附件公开下载摘要匹配；Pi用生产HTTPS及验签函数验证序号11，等于本机应用下限，按规则无新版本。稳定索引及设备渠道保持，正式latest仍v0.1.1；未重建或重签包。完整网页下载→安装任务未在本轮重复执行，早期隔离真实systemd证据保留原范围。

监控后续已逐项确认CPU、内存、磁盘I/O、根分区空间、温度及风扇RPM均有近期数值；见[当前指标覆盖与自然清理](pi-natural-quota-and-monitor.md)。
