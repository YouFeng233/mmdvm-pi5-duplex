# dev.8公开应用与开发渠道

[v0.1.2-dev.8](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.2-dev.8)已作为prerelease发布，提供application.zip、签名索引、公钥、公开校验信息、项目源码与SHA256SUMS。7个附件从公开URL重新下载后逐一匹配本机已验证文件；详见[结果](recording-fixtures/dev8-public-release.json)。

应用包沿用现役已安装的序号11原始字节，没有重签、重建或消费新序号。签名及362文件摘要重新验证。ZIP为7,780,433字节，SHA256为9ecabc2f6a224a372f3a343063bd9ef7b682e8a74e2043bb8281995621640f09。开发索引updates/preview.json现在指向该公开资产，正式索引不改；正式latest仍v0.1.1，v0.1.0镜像未改。

本包要求更新运行时schema 2；旧运行时会拒绝，不能绕过校验。它是应用包而非整卡镜像，不刷写板载固件。现役已是序号11，检查相同序号应报告无新版本，不需要再次安装。现场目前选择稳定渠道，因此不会自动变成开发渠道。

这是发布和下载验证，不替代E8628i双时隙RF/PTT验收。网络下行已由用户试听确认清晰。NFS默认关闭，现役热点未重启。本轮首次发布因短提交号被API拒绝，没有创建Release；确认不存在后使用完整已推送提交号成功发布，未覆盖旧资产。
