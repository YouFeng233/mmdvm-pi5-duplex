# Preview 11 开发预览

状态：[Preview 11 development已公开发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.11-dev)。77项镜像内应用、30项出厂和80项完整桌面冷启动通过，确认正常关机；23项附件服务端摘要、22项小附件匿名完整下载及镜像匿名XZ头部核验通过。现机和已发布 Preview 10 development 保持原样。

本版纳入已经复现并修复的加密密钥FIFO路径阻塞问题。仍默认关闭实验射频加密，正常Web保存使用合规正规文件。详细问题及独立核心验证见[密钥加载修复](rf-privacy-key-loading.md)：20项原生加载检查和612个最终语音突发的完整ARM64 Host/Gateway回归通过，关闭加密时276个串口帧与原核心逐字节相同。

这些独立核心结果与本候选的镜像检查分别记录。现已通过[77项镜像内应用](validation/preview-11/rootfs-tests.log)、[30项出厂](validation/preview-11/public-factory-checks.json)及[80项完整桌面冷启动](validation/preview-11/gui-cold-boot-verification.json)，并确认正常关机；[运行来源](validation/preview-11/gui-run-provenance.json)绑定构建提交、原始摘要、候选内核及实际工具/测试脚本。本地压缩及完整解压核对已通过，[公开附件](validation/preview-11/public-release-verification.json)及[匿名下载](validation/preview-11/public-anonymous-verification.json)核验已通过。实物手台互通、真实板卡停止时序及物理断电仍待现场验证。

本次候选已刷新全部配置软件源并执行full-upgrade：已安装1665包，无待升级或held，本轮没有新包版本需要安装；Pi5内核为 `6.18.65+rpt-rpi-2712`。完整冷启动使用候选自己的v8兼容内核、独立测试副本和覆盖层，不修改生产设备树或候选内容。

![800×480 Caller页面，隔离测试无真实通话](validation/preview-11/preview-11-caller-800x480.png)

[打包核验](validation/preview-11/packaging-verification.json)确认本地压缩镜像为 1,646,923,104 字节，完整解压和导出复制摘要均一致；[传输差分重建](validation/preview-11/delta-verification.json)也已通过。文件名 `MMDVM-Pi5-DMR-Desktop-v0.1.0-preview.11-dev.img.xz`，位于项目根目录 `outputs/preview-11-dev-candidate`，附带可移植的 `SHA256SUMS`。新开发预览已公开发布，旧Preview10附件保持原样。

[GitHub重组作业](validation/preview-11/github-assembly-run.json)确认冻结工作流完成并通过原始/压缩摘要及完整流核对；公开附件与源码标签均已验证。
