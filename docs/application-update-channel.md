# 发布渠道下载（实验源码）

管理员更新页增加“检查并下载应用更新”。已登录管理员通过可信Origin和CSRF校验后，只能排队固定的`dmr-app-fetch.service`，提交体必须为空对象。网页不接受URL、命令或发布公钥。下载完成且验签通过后，版本进入已有暂存列表，由管理员另行选择安装。

渠道由出厂/发布流程在`/etc/dmr-updates/channel.json`配置，正规文件和父目录须属root且不可被组或其他用户写入。格式：

```json
{"schema":1,"product":"mmdvm-pi5-duplex","name":"preview","key_id":"与bootstrap.json及发布公钥对应的SHA256","bundle_url":"https://updates.example.invalid/application.zip"}
```

`name`只接受`preview`或`stable`；示例地址不可用于实际更新。公钥、bootstrap及最高已提交序号继续由现有信任机制管理。未配信任或渠道时不发网络请求。正式渠道仍未配置，不能把测试签名当作正式发布。

下载复用既有HTTPS证书校验、禁止降级重定向、大小/时间限制和Ed25519验签。源可重定向到HTTPS资产服务器；签名和文件摘要才是载荷安装授权。渠道在下载后重新核对。有效签名包的序号不高于本机已提交下限时，返回“当前没有可安装的新版本”，不重复暂存；此结果仅描述该渠道此次返回的包，尚无带有效期的发布元数据或全局最新性保证。

后台任务持有更新锁，等待网络期间不持有配置锁，状态读取继续可用；受控配置写入和安装不能同时进行。待恢复事务会在网络请求前阻止下载。任务不停止无线服务、不自动安装或重启。下载结果只记录成功/失败、版本/序号和暂存ID，不记录URL、下载响应或原始错误；安装仍独立重新验签。

186项完整ARM64隔离回归通过，无跳过，含本地真实HTTPS及签名测试；systemd排队动作使用模拟runner，另用systemd-analyze检查新单元依赖图。浏览器合成夹具观察中英文、登录返回、下载状态、按钮禁用和完成后可安装版本。该轮未运行真实下载单元，后续服务验收见下节。正式密钥/发布渠道、系统包与内核更新、配置迁移、设备内暂存包清理仍待完成。现机业务服务和配置未改动，Preview12附件未更新。

[验证摘要](validation/update-channel-arm64.json) · [应用维护流程](application-update-worker.md)。


## 真实后台服务验收

后续离线ARM64完整VM检查150项全部通过并正常关机，包含真正systemd下载服务与原有应用更新流程。使用虚拟机内临时CA证书和临时发布签名密钥；下载服务走默认CA验证，没有跳过证书校验。正常HTTPS包下载、坏归档拒绝、HTTPS向HTTP重定向拒绝且无明文请求、错误后正常重试均通过。等待下载期间状态和配置读取可用，配置写入/安装互斥；下载本身不重启应用，账户与设置保持一致。

实际下载得到的暂存包随后经管理员HTTP提交安装成功。再次获取同一已安装序号，服务返回无新版本，不把它误报为失败。既有坏应用健康失败回退与真实更新进程中断恢复检查也继续通过。原生RF服务明确停止，不能当作实际无线通话验收。

首次尝试在成功完成第一包下载后，测试观察器等待超时，整轮明确记录为失败。观察器改为检查新写入结果加实际终止状态后，第二轮完整通过；未修改生产下载逻辑来放宽测试。两个尝试的日志与截图已导出本地，测试磁盘副本按用户要求及时删除，不能宣称仍保留整盘重放能力。新测试助手、标记和测试CA已加入工厂禁止项。

[真实服务验证摘要](validation/update-channel-systemd.json) · [Docker测试副本清理](docker-test-cleanup.md)。正式发布信任、设备实装、系统/内核更新与迁移仍待完成，Preview12附件未变化。


## 带签名的版本索引（后续源码）

固定包地址模式继续兼容。为持续发现新Preview且不改写旧发布附件，新增索引模式；根权限预配的channel.json把`bundle_url`替换为`index_url`，两者不能同时出现：

```json
{"schema":1,"product":"mmdvm-pi5-duplex","name":"preview","key_id":"与bootstrap和发布公钥对应的SHA256","index_url":"https://updates.example.invalid/preview.json"}
```

这仍是不可用的示例地址，正式信任和渠道尚未部署。索引外层只有base64编码的原始metadata与Ed25519签名，设备用既有发布公钥验签原始字节后才使用其中的下载URL。签名内容绑定产品、ARM64、应用种类、stable/preview渠道、公钥ID、版本、发布序号、ZIP摘要、签发与到期时间；索引最多16KiB，HTTPS不允许降级。

默认索引有效期30天，最长90天，允许最多5分钟签发时钟偏差。设备时间须正确；过期或异常未来时间拒绝发现更新。发布者可以给同一不可变包重新签发索引，无需修改包或已有发布附件。索引不是完整TUF实现，也不证明全局最新：有效期内首次见到的旧签名索引仍可能高于本机安装下限。

每个渠道在受保护的`/var/lib/dmr-updates/index-preview.json`或`index-stable.json`持久保存最高已见索引序号及版本/摘要身份。拒绝较旧索引和同序号换包；同一包更新索引有效期或URL允许。序号状态损坏、链接或公钥不符会拒绝继续，不自动重置。此状态独立于最高已安装序号，下载失败也不降低已见序号。密钥轮换和旧状态迁移仍待实现。

有效索引不高于已安装下限时直接返回无新版本，不再次下载ZIP。需要下载时，实际ZIP仍须通过原有发布验签，其版本、序号和整体摘要还必须与索引一致，才能暂存。索引过期约束网络发现，不追溯撤销已经合法暂存的包；安装仍按包签名及已安装序号校验。

发布者工具为`scripts/build-update-index.py`，从实际已签名包读取版本/序号/摘要并用同一Ed25519私钥签索引；不接受手填包摘要，不覆盖既有输出。示例：

```sh
python3 scripts/build-update-index.py --bundle application.zip --signing-key /secure/release.pem --bundle-url https://updates.example.invalid/releases/version/application.zip --channel preview --output preview-index.json --validity-days 30
```

先发布并核对不可变包，再发布新的索引；私钥不进入仓库、镜像或网页。有效期届满前需续签索引，当前没有自动续签发布任务。正式密钥管理与出厂bootstrap仍待接入。

[197项ARM64隔离回归](validation/release-index-arm64.json)全部通过，包含11项新增签名索引检查及真实HTTPS索引→ZIP链路、摘要/版本/序号不一致拒绝。此前150项完整VM验收使用固定包地址模式，不能直接当作本索引模式的真实systemd验收。现机和已发布Preview12保持原样；本轮未创建Docker volume。


## 工厂公钥与渠道预置（后续源码）

`scripts/install-update-runtime.py`可从当前构建源码的`deploy/update-trust/`读取且只读取三份公开输入：`release-ed25519.der`、`bootstrap.json`和`channel.json`。公钥须为44字节Ed25519 SPKI DER，bootstrap绑定产品、公钥摘要和最低序号；正式工厂渠道只接受签名索引`index_url`，须为不含凭据、query或fragment的公开HTTPS地址。输入中的私钥PEM、额外文件、链接、重复JSON字段或不一致身份均拒绝。

该目录目前尚未创建正式材料。没有公开输入时不生成默认密钥，不自动信任测试包；`runtime.json`会记录`release_trust.configured=false`。正式配置存在时，输入必须全部校验通过后才开始安装，公钥目录以同目录临时目录同步后切入，文件0644、目录0755；metadata只记录公钥ID、最低序号、渠道和公开文件摘要，不记录URL或私钥。

工具只用于离线、未配置镜像，须`DMR_IMAGE_BUILD=1`；直接目标为`/`时还要求ARM64和root。已有业务配置、Web账户、Tunnel/Tailscale身份、更新请求/结果/事务/下载/暂存记录或私有快照时拒绝。root管理员手工绕过不在此约束内，不能把环境变量本身视为强认证。

复用干净工厂基线可保持同一公钥与相同渠道，仅提高最低序号，不能下降、静默换公钥或渠道。最低序号由发布流程明确提供，不能从版本字符串猜测。既有信任存在而当前源码没有公开输入时拒绝构建；finalize/revise入口也拒绝沿用旧镜像中当前源码未提供的信任目录。密钥轮换与配置设备的信任迁移另需流程，不能运行工厂工具替代。

从头构建的`prepare-image.sh`已补入独立更新器安装脚本，供后续rootfs/features步骤使用。源码中的`deploy`按现有流程进入安装源，因此发布私钥必须始终存放在仓库和镜像源之外，不能只靠文件名检查防泄漏。

[204项ARM64隔离回归](validation/factory-update-trust-arm64.json)全部通过，无跳过。验证使用临时公钥和临时工厂根目录，实际更新消费者能读取预置结果；没有生成或部署正式签名私钥，没有完整重建/发布新镜像，现机与Preview12附件未变化。本轮临时容器已删除，没有创建Docker volume。
