# 验收状态：监控、电源、本地录音与NFS

**完整目标尚未完成。** 现役为0.1.2-dev.6／应用序号9、独立运行时序号2；录音组件已安装但采集关闭、授权为空、NFS关闭。不能将发布镜像、服务在线、合成WAV或隔离重启当作真实RF通话验收。现役卡是否来自v0.1.0镜像仍未确认。

| 原始要求 | 已有直接证据 | 仍缺或受限 |
| --- | --- | --- |
| Pi Netdata、本地认证、v3时间范围及字体 | 早期实际Pi报告核对真实CPU数据点、时间窗随采样推进且匹配采样时间、字体加载、目视截图、掉线503且热点继续；源见[Netdata](../netdata.md) | dev.6更新后未重做登录浏览器验收；不能用SVG数量或Mac结果代替 |
| 管理员二次确认整机重启、忙时等待、启动后恢复 | [电源守卫](../power-management.md)、[真实隔离内核及NFS队列组合](../nfs-reboot-validation.md) | 现役未重启，且当前空闲准入因板卡证据不足被拒绝 |
| AMBE+2变可播放WAV | [实际Pi非root合成解码](recording-pi-decoder-preflight.md)，2.4秒PCM WAV与参考一致 | 未取得E8628i可懂人声 |
| 每PTT分段、TS1/TS2、方向/ID/TG、不重复、不解密 | [数据链路及隔离测试](../recording-development.md)，真实tap／原生解码／持久层；加密及未知信令拒绝 | 实际厂商头、两时隙RF/PTT仍未验 |
| 网页筛选、回放、空间与归档状态 | [合成浏览器26项](recording-fixtures/browser-result.json)；[现役RPC与401保护](recording-component-pi-live.md) | 没有现役真实语音的管理员浏览器回放／听音 |
| 50GB逻辑上限、7天或关闭按天清理、低空间暂停、只清理完成项目文件 | [存储与容量隔离证据](../recording-development.md) | 现役仅256MB默认额度与零录音，不做填满32GB卡试验 |
| 可选NFS挂载核对、WAV+JSON临时复制、断线补传及跨启动队列 | [真实隔离NFS](../nfs-kernel-validation.md)、[组合恢复](../nfs-reboot-validation.md) | 现役NFS关闭；没有连接或清理真实NAS |
| 录音前后资源及转发丢帧 | [实际Pi空闲基线](recording-component-pi-live.md) | 未启用录音，不能推算实际解码开销或宣称RF零丢帧 |

## 本次只读发现：现役电源准入

固定守卫单元与预期字节一致、无drop-in、无需reload、状态inactive、没有排队任务或重启凭证。Power.status报告 available=true、can_prepare=false。当前遥测为非演示、broker连接、Host/Gateway active且时间新鲜；modem.open为未知。

同一Host实例仍有近期日志，但匹配连接初始化／恢复／失败事件的有界查询无结果，返回1、stderr空。只能证明当前缺少保留证据，尚未确认缺失原因；不能由此判断板卡故障或擅自宣布就绪。本轮没有改日志设置、打开UART、重启Host、准备／提交重启或降低保护。

## 继续条件与操作边界

真实验收需明确授权信道并实际操作 E8628i：TS1／TS2分别PTT，核对可懂语音、分段和元数据，再做浏览器听音及同范围资源／转发丢帧对比。此前授权问题尚未得到回复，采集继续关闭；不自动录公共TG91／46001，不向现役Host/Gateway注入合成报文。

本地回放完成后再开展后续容量与可选NFS验收；真实NAS未指定时保持关闭。既有隔离NFS结果保留原范围，无需重复绿色矩阵来替代缺失的实机语音。网页版本更新功能按用户要求最后验收，stable/dev定义不变，v0.1.0镜像不改写。

实际CPU半核配额和24任务上限已生效；本次启动没有memory控制器，96/128 MiB只是配置，内存硬限额未生效。没有为此改启动参数或重启。配置、启停与保留数据的回退方法见各阶段文档。语音转文字、云端上传、短信、Radio Check、GPS均未扩入范围。

[机器可读核对表](recording-fixtures/goal-acceptance-status.json)不包含私人截图、账户数据或会话凭据。各阶段文档中的旧“尚未安装”段落是历史，以这份汇总及最新实机记录为准。


## 用户授权与现役状态更新

用户已明确允许所有Talkgroup，现役dev.7已启用TS1/TS2 × RF/NET四项所有组呼授权，实际网络组呼WAV已生成并验证格式；此前未授权／采集关闭状态是历史。NFS仍关闭，私呼及加密边界保持；真实手台PTT及人工听音仍未验收。见[最新实机记录](all-talkgroups-pi-live.md)。


## 后续实际双时隙与浏览器状态

TS1／TS2真实NET录音、RPC目标筛选及标准WAV读取已通过；15秒启用采样和256MB额度附近的自然观察已留证。实际内置浏览器当前要求原管理员登录，尚未验证现役播放器。见[真实RPC与网页登录前记录](real-recording-rpc-pi.md)，不将NET样本替代E8628i RF验收。
