# Preview14 应用更新（待验收）

状态：已生成正式签名包，正在隔离ARM64成品副本中验证安装与完整回归；尚未发布，公共preview索引仍为Preview13。不是可用Rufus刷写的TF镜像。

修复：当前Host调用没有可用连接日志或诊断查询失败时，通信状态显示未知，不再误报板卡断线并提前清理活动Caller。明确故障、Host停止、MQTT断开与超时仍按原规则处理中断。中英文主页与管理页同步提示。[原因和现场热修复](validation/diagnostics-evidence-unknown/README.md)。

应用版本 `0.1.0-preview.14-dev`，发布序号2，公钥仍为 `e38cd8eccd2912560b259bc4f6bacf4ee92780d1fdf66bf73e7a53746ef48dab`。应用ZIP为1,253,586字节，SHA256为 `95966b9339ed2f335adb38c72ae03c523fc9ea81cfe3f5fa862b64eb2bc001c9`。297个载荷文件中仅版本号、diagnostics.py、app.js、settings.js和i18n.js变化，源码比较允许指定UTF-8文本的CRLF/LF差异，字体等二进制仍逐字节一致。安装始终取签名包原始字节。

预期交付方式：已使用Preview13完整镜像的设备，在 `/settings/updates` 检查和安装应用更新。维护时短暂停启网页、控制和OLED，原有登录会话清除，需要重新登录；Web管理员和保存的业务设置保留。当前验收正在使用Preview13出厂公钥和独立运行时安装真实签名包，不替换测试公钥，也不覆盖成品应用源码。

现场机器仍基于9-dev，仅针对性热修复上述诊断；没有安装完整升级器。Preview12及更早完整镜像首次使用该更新机制需刷写Preview13。当前应用ZIP不包含内核、系统包、原生Host/Gateway、MCU或独立规划命令 `dmr-update-plan`；规划命令的源码修正仍待后续完整镜像交付。Preview13原镜像及签名包保持不变。

实际手台双向语音、白名单射频行为、实体OLED和未来七英寸显示/触摸仍需要现场验收；虚拟机和合成Caller检查不替代这些范围。
