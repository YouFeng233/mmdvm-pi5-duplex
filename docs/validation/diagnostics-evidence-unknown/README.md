# 日志证据缺失不再误报板卡断线

实机只读核对发现：Host/Gateway均运行，BM显示连接，但诊断显示 `open=false, problem=diagnostics_unavailable`。精确查询当前Host调用的连接日志在0.143秒返回1、无stdout/stderr；这是无匹配记录，不是查询超时。仅凭这个结果不能判断双工板当前是否连通，也不证明具体为何没有记录。

原代码把journalctl无匹配或查询错误等同通信失败；Caller状态层据 `open=false` 清理活动通话。因此缺少诊断证据会误报断线并过早把Caller标成中断。修复增加明确的未知态：没有证据或查询失败返回 `open=null`；Host未运行、初始化未完成及明确串口故障仍为false；只有完整初始化/恢复记录为true。不会沿用旧成功记录假装仍连接。

主页和管理页为未知状态显示中英文诊断提示。活动Caller继续依据实际收到的遥测事件更新；明确false、Host停止、MQTT断开和超时清理仍保留。6项ARM64诊断、11项Caller测试和6项Windows Edge真实HTTP/DOM检查通过；合成浏览器截图已视觉检查，不能作为实际射频、OLED或BM通联证明。

现机9-dev已热修复诊断及三份静态提示，先备份再原子写入，仅重启dmr-control。Host/Gateway/网页/OLED的运行实例、业务配置均未变，BM仍连接。随后只读复核温度43°C、风扇10725RPM、OLED仍发送且每30秒1像素微移；这些是当时读数。HTTP的三份资源与部署字节匹配。真实双向语音仍待用户确认，修复后的“通信状态未知”不等于故障已经排除。

[诊断查询](journal-query.json)、[专项测试](focused-tests.json)、[浏览器检查](browser-verification.json)、[实机热修复](live-hotfix.json)、[事后只读核对](readonly-after.json)、[静态资源核对](http-assets.json)。没有发布实际Caller资料、密码、密钥或完整业务日志。测试容器已自动清理，未新增卷。

已发布Preview13镜像和签名应用包仍保持原样，包含旧诊断行为；本修复已在main及现场9-dev生效，后续需通过新应用版本/完整镜像交付，不冒充旧附件已修复。
