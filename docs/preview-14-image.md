# Preview14 完整桌面镜像（发布准备）

此交付与已公开的[Preview14应用更新](preview-14.md)分别发布：应用版本及签名序号均为 `0.1.0-preview.14-dev / 2`，新完整镜像预装正式签名包和对应出厂最低序号，避免先刷Preview13再更新应用。计划使用独立发布标签 `v0.1.0-preview.14-image-dev`，当前尚未有可下载成品，不要把应用ZIP作为TF镜像刷写。

构建以只读Preview13公开原件为底座，输出新文件，刷新全部配置的稳定软件源并执行full-upgrade。新镜像同时安装修正后的独立只读规划命令 `sudo dmr-update-plan`；直接执行也禁止Python字节码缓存，程序及信任文件校验不等同systemd服务或安装权限确认。出厂检查将实际运行该命令并再次核对签名应用，排除新引入的测试标记、测试包和浏览器夹具。

新镜像继续使用用户要求的系统账户 `pi-star / raspberry`、首访Web管理员引导、DMR双工、默认关闭的白名单和实验加密、OLED微移、七英寸自动浏览器及中英文。现机不重刷、不更换原生核心；完整镜像仍需冷启动和现场硬件验收后分别说明。Cloudflare账户与Tunnel路由也不会预置用户凭据。

已完成：实际ARM64镜像内214项应用测试无跳过，31项出厂检查，以及新成品副本188项完整冷启动/签名索引/Caller/规划命令检查，正常关机。未覆盖成品应用源码。稳定源刷新后8个D-Bus包更新至1.16.6-0+deb13u1，1,665包无剩余升级或held；内核仍为6.18.65（当前配置稳定源未提供更高版本）。只读核对磁盘内dpkg数据库与旁置清单一致。

[出厂记录](validation/preview-14-image/factory-build.json)、[214项镜像内回归](validation/preview-14-image/rootfs-tests.log)、[188项冷启动检查](validation/preview-14-image/gui-cold-boot-verification.json)、[测试来源](validation/preview-14-image/gui-run-provenance.json)。压缩及完整解压摘要核验已通过，正在准备独立GitHub发布；尚未公开下载。压缩1,667,786,856字节，原始12GiB；XZ SHA-256为 `5ea7858a007e1b3911cc832d3d4d2404067fda5aa9e5ce5250a027fe196274eb`。

以下为新成品内实际ARM64 Chromium呈现，Caller及连接状态使用合成API输入，不代表真实BM或射频连接。六张截图均已视觉检查，实体七英寸与OLED仍待现场验收。

![中文七英寸活动Caller](validation/preview-14-image/preview14-image-active-caller-screen-zh.png)

![中文电脑面板](validation/preview-14-image/preview14-image-active-caller-desktop-zh.png)
