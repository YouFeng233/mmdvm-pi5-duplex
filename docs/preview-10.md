# Preview 10 开发候选

状态：[Preview 10 development 已公开发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.10-dev)。完整桌面冷启动与镜像打包核对通过；23项公开附件大小/服务端摘要、22项小附件匿名完整下载及镜像匿名XZ头部已核对。现机配置和已发布 Preview 9 保持原样。

候选应用版本 `0.1.0-preview.10-dev`，生产内容冻结于提交 `09c64f3`；新增冷启动测试夹具冻结于 `ef8d94f`。从已发布 Preview 9 的原始镜像只读复制，基础 SHA-256 已核对。

## 本轮变化

- 管理页加入默认关闭的实验射频 AES-256 设置；密钥不回显，支持保留、替换及明确删除。BrandMeister 热点密码仍为独立设置。
- 配置事务失败或控制器中断时恢复原配置；未完成事务会阻止 Host 启动。控制连接中断返回服务不可用状态，避免被误报成用户输入错误。
- 镜像核心安装必须显式选择实验构建，并核对基础/扩展补丁、十个原生源码文件、上游锁、ARM64 ELF、二进制摘要及事务保护能力；对应源码包包括扩展构建脚本、许可证、作者和来源记录。
- 出厂检查拒绝预置射频密钥、加密策略、未完成事务、MI 状态及测试钩子。历史启动自测脚本只在内容与仓库逐字节一致时从新候选移除。
- 保留完整面板较粗字体、七种 OLED 型号与常见尺寸、默认 30 秒/1 像素防烧屏微移、独立管理员向导及七英寸 Caller 页面。

## 已完成的验证

[镜像内应用测试](validation/preview-10/rootfs-tests.log)共 77 项，全部通过、没有跳过。[出厂检查](validation/preview-10/public-factory-checks.json)共 30 项全部通过。[核心实际安装验证](validation/rf-privacy/image-core-integration.json)确认 ARM64 Host/Gateway 可运行及能力一致，并通过 14 项安装/源码包回归检查；候选的[对应源码检查](validation/preview-10/source-verification.json)核对 24 个文件。

[系统升级证据](validation/preview-10/upgrade/upgrade-verification.json)记录 2026-12-08 02:12 UTC 成功刷新全部已配置软件源并运行 full-upgrade：1,665 个软件包，没有待升级或 held 包，依赖检查和 dpkg 审计通过，本轮没有新版本需要安装。Pi 5 内核为 `6.18.65+rpt-rpi-2712`，兼容测试内核为 `6.18.65+rpt-rpi-v8`。这表示该时刻配置的软件源没有待更新项，不保证未来仍无更新。

候选封存后的文件系统检查通过。[完整 GUI 冷启动的 80 项检查](validation/preview-10/gui-cold-boot-verification.json)全部通过，确认正常关机；涵盖浏览器自动启动、首次 Web 管理员向导、实际配置保存、白名单/OLED开关、多语言、浏览器崩溃后重启清除会话，以及加密默认关闭、无密钥和实际核心能力检测。[运行来源记录](validation/preview-10/gui-run-provenance.json)绑定候选原始摘要、生产/测试提交、内核及测试脚本摘要。完整桌面使用独立副本和覆盖层测试，不把无 GPU Chromium 参数、模拟器 watchdog 配置、账户夹具或调试工具写回候选。

![800×480 Caller 页面，隔离测试无通话](validation/preview-10/preview-10-caller-800x480.png)

## 尚待验证

BI7JTA 实体板卡发送、白名单实际手台上行、各品牌加密互通、物理断电恢复及实体七英寸屏幕仍需现场验证。实验模式支持网络明文下行转射频加密及本地重复发射加密；暂不解密手台加密上行，该类上行会被拒绝上传。默认关闭，没有预置密钥。

## 本地镜像打包

[打包校验](validation/preview-10/packaging-verification.json)确认压缩镜像为 1,640,739,632 字节；完整解压后的 SHA-256 与已封存候选一致，导出到本机输出目录后再次核对压缩文件摘要。文件名为 `MMDVM-Pi5-DMR-Desktop-v0.1.0-preview.10-dev.img.xz`，本地输出目录为项目根目录下的 `outputs/preview-10-dev-candidate`，附带可移植的 `SHA256SUMS`。新的 GitHub 开发预览已发布，下载 `.img.xz` 镜像和 `SHA256SUMS`；见[公开附件核验](validation/preview-10/public-release-verification.json)与[匿名下载核验](validation/preview-10/public-anonymous-verification.json)。

[GitHub重组作业记录](validation/preview-10/github-assembly-run.json)确认冻结工作流执行成功，基础/差分、重建原始摘要、压缩摘要及完整流检查全部通过；[最新现机只读观测](validation/preview-10/live-readonly-state.json)确认BM连接、板卡打开、45.75–46.3°C及OLED微移相位跨周期变化，检查期间收发进程未重启。

发布后对相同核心补充[中止命令整帧EIO故障专项](rf-privacy-abort-failure-test.md)：四组全部通过，144个密文突发解密、480个RF明文上行突发核对。仅增加测试与证据，发布镜像和现机均未改动。

后续源码修复了手工把加密密钥路径指向无写入端FIFO时的阻塞，见[问题、20项加载器检查及612突发完整回归](rf-privacy-key-loading.md)。修复核心尚未重新打包发布，当前下载附件及现机不变；正常Web写入的正规密钥文件不受该错误路径影响。
