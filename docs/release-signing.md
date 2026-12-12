# 发布身份与本机签名

> 本文记录首次签名身份和早期候选，文中的版本和序号仅适用于当时。当前版本与验收边界见[开发交接](CODEX_HANDOFF.md)。

当前公开验签身份SHA256：

```
e38cd8eccd2912560b259bc4f6bacf4ee92780d1fdf66bf73e7a53746ef48dab
```

仓库`deploy/update-trust/`只包含Ed25519公钥、bootstrap和预览渠道配置三份公开文件。最低序号1与首次应用候选对应，签名索引地址已预定，但首次公开索引、应用发布附件和Preview13完整镜像尚未发布。源码版本进入0.1.0-preview.13-dev，已发布Preview12附件未改动。

## 私钥存放

正式身份以Windows DPAPI CurrentUser加密保存于本机仓库外的私有目录，不提交加密身份文件或明文私钥。工具不使用LOCAL_MACHINE共享解密标志。DPAPI通常要求原Windows账户与电脑环境；单独复制`.dpapi`文件不能保证换电脑后恢复。[微软CryptProtectData说明](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)、[完整性校验与解密](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptunprotectdata)。跨机加密备份和恢复尚未实现，Windows重装或账户环境丢失可能导致无法继续使用该发布身份。

`scripts/windows-release-signing.py`提供`init`、`info`、`public`、`sign`和`index`操作。既有身份不得再次初始化覆盖；`info`只显示公钥ID和下一序号，`public`只导出公钥。正式身份已初始化，日常不运行init。私钥路径必须在仓库之外，不接受符号链接或junction。

签名时解密内容通过stdin送入本地已固定镜像ID的离线Docker容器，明文私钥文件只创建在tmpfs。容器使用`--pull=never`、`--network none`、只读根目录、无额外capability、禁用core dump及容器swap。所有生成/签名容器均显式`--log-driver none`；stdout由调用进程在内存接收，不输出私钥。该设计不宣称清除宿主系统所有内存、分页或转储痕迹，也不能抵御已控制同一Windows账户的程序。

首次未公开身份在发现Docker默认日志可能记录生成输出后，连同其候选包一起弃用隔离。当前上述公钥由关闭Docker日志后的新身份生成，旧身份未提交、未部署，当前出厂配置只选择新公钥。

## 签名与序号

操作示例，KEY_FILE须替换为本机仓库外加密身份文件：

```powershell
python scripts/windows-release-signing.py info --key-file KEY_FILE
python scripts/windows-release-signing.py public --key-file KEY_FILE --public-key build/release-public.der
```

`sign`接受应用源码、版本、全局递增序号、不可变下载URL、渠道和新输出目录；输出签名应用ZIP、索引、公钥与公开校验记录。原生测试使用一次性密钥，实际正式候选已签为序号1，下一可用序号为2。工具用Windows进程锁串行读取/保留序号，签名前先持久消耗，失败也不复用；不覆盖已有输出。该本机状态不能替代发布前核对历史，也不能抵御恢复旧身份备份导致的计数倒退。

`index`从既有签名ZIP重新签发索引，保留ZIP字节、版本、序号和摘要，不重新消耗应用序号；包须能用当前公钥验签且属于该身份已消耗的序号。默认索引有效30天，最长90天。续签用于保持渠道索引有效，不重写已发布包。所有发布前仍需核对实际上传资产、当前公钥和渠道记录。

首个当前身份候选包含297个运行时文件，版本0.1.0-preview.13-dev、序号1，ZIP摘要：

```
1872b4f98e251f2f57de472d312986638e99221beb6602253b0e5b9a0f5d9535
```

它只在本地保存，树莓派ARM64仅做验签且通过；未安装、未公开。后续镜像必须对应选定候选的应用内容及出厂序号，源码若变化需产生新序号，不能改写序号1的包。候选记录绑定实际打包字节，构建时需明确处理Git行尾转换，不能仅用版本字符串代替内容一致性。

[验证记录](validation/release-identity.json)：205项ARM64隔离回归、4项Windows原生检查，以及当前候选在真实Pi5上的包/索引验签。生产业务服务与配置未变，没有传输私钥，也没有新增Docker volume。签名索引真实systemd联调、完整镜像发布及现场硬件验收继续进行。
