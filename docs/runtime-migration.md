# 冻结更新组件的独立迁移：存储层验证

状态：签名包和目录事务原语已通过隔离测试；**尚无现役安装 CLI、Web 入口或 systemd 维护 guard，不能当作已完成热更新功能使用。** 普通应用包仍不能更新 `/usr/lib/dmr-updater`。`install-update-runtime.py` 仍只允许全新离线出厂树，不能用环境变量绕过已配置设备检查。

## 为什么先做这一步

现役设备只读核对到的冻结组件仍是录音维护 schema 0。它不能被新版应用包顺带覆盖；安装录音组件之前，必须先让独立更新器理解录音服务和归档队列。本阶段仅解决该迁移所需的签名与文件事务。完整功能更新、Stable／Dev 渠道、核心模块与系统小更新的网页验收仍在后续，不改写已发布的 v0.1.0 镜像。

## 包的边界

`scripts/build-runtime-bundle.py` 从新的离线出厂树生成 Ed25519 签名 ZIP。manifest 使用独立的 `kind=frozen-runtime`、硬件／架构／系统目标、版本和递增序号；序号与普通应用发布序号分开。只允许固定的 13 个文件：原有 8 个维护模块、固定 `__init__.py`、两个 Python 入口和两个外部 shell 入口。签名仅含公开代码与摘要，不包含设备配置、账户库、录音或私钥。

验证器检查公钥、签名、固定文件集、摘要、大小、权限声明和 Python 语法，拒绝重复 ZIP／JSON 字段、链接、异常压缩方法、旧序号及应用类型包。验证只编译代码，不执行代码。元数据中的目标清单通过格式检查，不等于已经确认本机适配；后续安装 guard 必须与实际设备核对。

Linux 构建示例（在仓库根目录，目标目录必须是新建的离线临时目录）：

```sh
factory=$(mktemp -d)
DMR_IMAGE_BUILD=1 python3 -B scripts/install-update-runtime.py \
  --root "$factory" --source dashboard/dmr_dashboard --deploy deploy
python3 -B scripts/build-runtime-bundle.py \
  --factory-root "$factory" --signing-key /secure/local/runtime-key.pem \
  --targets /secure/local/runtime-targets.json \
  --version 0.1.2-dev.4 --sequence 1 --output /tmp/runtime-test.zip
```

这只是生成包，输出明确为 `installed=false`。示例序号、版本和密钥路径是测试占位，不代表已发布版本或现役可信密钥；首次迁移必须使用设备已经信任的发布公钥，不能借此旋转信任或渠道。

## 目录事务原语

`runtime_store.py` 没有命令行或自动安装调用方。调用方必须提供维护 guard 和候选／激活后的健康检查；存储层本身不能证明无线服务安全。它持有现有 `dmr-updates.lock`，拒绝未完成的应用、系统或组件事务；第一阶段还拒绝已存在的录音服务、tmpfiles 或 RPC 套接字。

两个外部 shell 入口要求与现有文件逐字节相同，保持原路径与执行参数。本次仅交换 `/usr/lib` 下整个库目录：11 个代码文件和根据已验证内容生成的 `runtime.json`。新元数据保留原 `release_trust`，不改 `/etc/dmr-updates` 或应用发布序号。候选目录、文件和父目录先 fsync，事务状态先持久化，再执行同一目录中的 `renameat2(RENAME_EXCHANGE)`；没有先移走原目录再移入新目录的降级路径。原子交换语义依据 [Linux rename 手册](https://man7.org/linux/man-pages/man2/rename.2.html)。

状态写在独立的 `/var/lib/dmr-runtime-updates/state.json`，记录两个目录的完整身份和递增序号。事务完成前中断，显式恢复根据两个目录身份退回该事务开始时的库；健康检查失败也保留日志等待恢复。回退操作本身中断时，同样先恢复到回退开始前，再重试回退。已提交事务不会被当作失败恢复。回退不降低序号，旧签名包不能重放。当前原语在准备日志持久化时即消耗序号；失败恢复后也不接受同序号重试，这项限制须在最终更新流程中明确处理。

快照保留，不自动删除；最多允许 32 个本项目的隐藏运行时快照目录，满额时拒绝新的安装，仍允许恢复和回退。损坏、未知或未完成的目录保留供检查，不猜测其内容，不执行递归清理。中断注入测试覆盖程序执行阶段，**不代表已验证突然断电时底层 TF 卡的持久性保证**。

## 本阶段实测

[公开测试记录](validation/runtime-migration-storage.json)：45 项测试全部通过，无跳过。使用无网络、无特权的 ARM64 Linux 用户态容器与真实 OpenSSL、真实 Linux 文件系统目录交换；仓库只读挂载，合成设备目录位于容器临时空间。宿主为 x86_64，经 ARM64 用户态模拟运行；这不是完整 ARM64 内核或物理 Pi 5 验收。

覆盖签名拒绝、连续版本更新、准备／交换／健康检查后的中断、恢复本身再次中断、回退重试、版本序号保留、原配置／账户／渠道／应用序号及两个外部入口不变、锁忙、已安装录音组件、异常备份和快照满额。测试中的“账户库”是合成标记文件，不是登录认证或 SQLite 重启验收。旧 schema 0 仅在临时目录中模拟元数据，尚未用现役精确旧库做完整 systemd 验证。

复现：

```sh
python3 -B -m unittest discover -s tests -p 'test_runtime_*.py' -v
```

## 仍须完成的现役接入

- 对实际 DT 型号、ARM64、Debian 大版本、固定可信公钥与安装依赖进行独立检查。
- 在持有全局维护锁时，持久保存管理服务原状态；阻止新维护入口，等待旧 worker 排空。检查依赖图，避免停止管理页时连停 Host／Gateway；不要停早期 app-recover 服务。
- 候选库必须在新进程里完成 import 与系统总线能力检查，不能让已加载旧模块的进程冒充新版本探测。
- 管理服务停止后再核对私有配置与账户库摘要，避免把 SQLite 正常 checkpoint 误当迁移改写；事务前后检查 Host／Gateway PID、InvocationID、NRestarts。
- 用精确旧库、真实 systemd 以及维护进程 SIGKILL 测试安装、回退和再次恢复，包括管理服务原状态恢复；随后才提供 SSH 安装入口。现役设备尚未执行本阶段迁移。
- 录音组件安装与新版系统软件包维护协调仍须单独接入。物理 E8628i 的 TS1／TS2 可懂语音、回放听音和转发开销仍分别验收。