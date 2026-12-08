# Preview14 应用更新

状态：[Preview14应用预览已公开发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.14-dev)，七个附件已匿名完整下载核对。正式公钥安装验收112项及更新后214项应用回归通过，后者无跳过，正常关机。公共preview签名索引已切换到序号2。不是可用Rufus刷写的TF镜像。

修复：当前Host调用没有可用连接日志或诊断查询失败时，通信状态显示未知，不再误报板卡断线并提前清理活动Caller。明确故障、Host停止、MQTT断开与超时仍按原规则处理中断。中英文主页与管理页同步提示。[原因和现场热修复](validation/diagnostics-evidence-unknown/README.md)。

应用版本 `0.1.0-preview.14-dev`，发布序号2，公钥仍为 `e38cd8eccd2912560b259bc4f6bacf4ee92780d1fdf66bf73e7a53746ef48dab`。应用ZIP为1,253,586字节，SHA256为 `95966b9339ed2f335adb38c72ae03c523fc9ea81cfe3f5fa862b64eb2bc001c9`。297个载荷文件中仅版本号、diagnostics.py、app.js、settings.js和i18n.js变化，源码比较允许指定UTF-8文本的CRLF/LF差异，字体等二进制仍逐字节一致。安装始终取签名包原始字节。

预期交付方式：已使用Preview13完整镜像的设备，在 `/settings/updates` 检查和安装应用更新。维护时短暂停启网页、控制和OLED，原有登录会话清除，需要重新登录；Web管理员和保存的业务设置保留。本次验收使用Preview13出厂公钥和独立运行时安装真实签名包，公钥未更换，安装前没有覆盖成品应用源码；297个安装文件均与签名载荷摘要相符。独立更新器、原生服务实例、管理员及配置保留。本次包从本地暂存，公网下载链路另行验证，未重跑故障包回滚专项。

现场机器仍基于9-dev，仅针对性热修复上述诊断；没有安装完整升级器。Preview12及更早完整镜像首次使用该更新机制需刷写Preview13。当前应用ZIP不包含内核、系统包、原生Host/Gateway、MCU或独立规划命令 `dmr-update-plan`；规划命令的源码修正仍待后续完整镜像交付。Preview13原镜像及签名包保持不变。

实际手台双向语音、白名单射频行为、实体OLED和未来七英寸显示/触摸仍需要现场验收；虚拟机和合成Caller检查不替代这些范围。

[正式安装检查](validation/preview-14/gui-cold-boot-verification.json)、[来源记录](validation/preview-14/formal-install-provenance.json)、[无跳过的214项应用回归](validation/preview-14/installed-application-tests.log)、[源码与载荷对应](validation/preview-14/application-source-verification.json)。三个截图仅为安装前Preview13的空闲/首次引导页面，已视觉检查；不是新版本的实体屏幕或通联验收。

[七个公开附件核验](validation/preview-14/public-release-verification.json)通过；记录中的索引未激活状态是附件核验当时的发布顺序，索引随后单独切换。[实机临时根目录下载/暂存](validation/preview-14/public-index-pi-verification.json)已通过：实际Preview13客户端取得公共签名索引及ZIP，297个暂存载荷摘要匹配；实际默认CA与正式签名校验成功。临时根目录已删除，未安装到现机，服务、配置、生产程序均未改变。
