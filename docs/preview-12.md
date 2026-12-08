# Preview 12 development 候选

状态：[Preview 12 development已公开发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.12-dev)。83项镜像内应用、30项出厂及80项完整桌面冷启动通过；23项公开附件大小及服务端摘要、22项小附件匿名完整下载和镜像匿名XZ头部核对通过。旧Preview11保持原样。

本候选把两项已在现机热更新的修复纳入完整镜像：

- [双工板运行中断连与恢复检测](validation/modem-runtime-diagnostics.md)，包含真实 journalctl 逆序输出的处理。
- [Host/双工板故障后的活动Caller清理](validation/caller-radio-interruption.md)，网页和OLED保留历史并结束活动状态。

发布前源代码的Linux ARM64回归为83项、81通过、2环境相关跳过；现机分别通过4项诊断和10项状态/OLED专项检查。这些结果不能替代本候选镜像内、出厂和完整桌面冷启动检查；后者须重新执行并记录。

使用出厂干净的Preview11只读母镜像，生成独立新文件，刷新稳定软件源并升级可用包；原生实验核心沿用已验证的v4构建，AES默认关闭且无预设密钥。现机不替换核心、不刷卡、不刷板卡MCU。

发布仍须包含镜像摘要、完整对应源码、精确软件包清单和验证记录。实体七英寸HDMI/DSI输出与触摸、BI7JTA双向收发/白名单手台上行、真实手台加密互通及断电恢复仍需现场验收；候选构建不代表这些项目已通过。

已完成的候选检查：83项实际镜像内ARM64应用测试全部通过，无跳过；30项出厂检查全部通过。2026-12-08 04:13 UTC刷新所有已配置软件源后，1,665包无待升级/held、无新增包变化，Pi5内核6.18.65+rpt-rpi-2712。见[应用日志](validation/preview-12/rootfs-tests.log)、[出厂检查](validation/preview-12/public-factory-checks.json)和[系统升级](validation/preview-12/upgrade/upgrade-verification.json)。

构建源码冻结于317552e2c72496e4657f68a98454f7068a984f0d0c2de067ca0aa771784f6f5c。完整冷启动在独立副本与写时复制层执行，QEMU使用本候选提取的内核，物理Pi与已发布镜像均不受影响。冷启动、压缩和公开附件核对已通过。

80项完整桌面冷启动检查全部通过，正常关机已确认。实际Chromium的800×480 Caller与首次管理员页面截图已检查；本夹具无实际通话，空闲页面不作为真实通话或国旗字段验收。见[冷启动结果](validation/preview-12/gui-cold-boot-verification.json)、[来源记录](validation/preview-12/gui-run-provenance.json)及[压缩校验](validation/preview-12/packaging-verification.json)。压缩镜像1,650,890,856字节，原始12GiB，完整解压摘要一致。

![800×480 Caller页面](validation/preview-12/preview-12-caller-800x480.png)

系统SSH账户`pi-star / raspberry`，首次Web访问创建独立管理员；电脑`/dashboard`，屏幕`/screen`，管理`/settings`。完整镜像未刷入现机，现机仅有此前应用热更新。按[现场验收](preview-12-acceptance.md)核对真实板卡、手台及屏幕。

[GitHub独立重组任务](https://github.com/YouFeng233/mmdvm-pi5-duplex/actions/runs/47985897796)已成功结束，重组原始摘要与压缩摘要均与本地候选相同，XZ完整性通过；实际任务结果见[记录](validation/preview-12/github-assembly-run.json)。

发布后新增[本版完整Caller/白名单链路](validation/preview-12/caller-pipeline-arm64.json)：12组上行、4组下行、真实MQTT/资料库/HTTP/OLED软件渲染通过；[执行记录](validation/preview-12/caller-pipeline-provenance.json)确认核心及应用摘要与发布镜像一致。该补充记录没有改动已发布镜像，也不替代实物收发和屏幕验收。
