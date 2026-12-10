# NFS 归档开发：复制与持久队列已验证，后台调度尚未接入

当前不是可用的完整归档版本。生产配置仍拒绝启用 NFS；没有修改现役热点。已实现并验证独立子进程复制一段完成的 WAV＋JSON。本地持久队列和退避事务已实现；自动后台调度、网页配置及真实队列整机重启恢复是下一阶段。

## 复制边界

录音必须属于本项目、已经完成且明确要求归档。子进程接收封存请求和只读音频 FD，校验 PCM WAV、完整摘要与元数据；不继承 SQLite、录音实例锁或转发接口。NAS I/O 全部在子进程，不能阻塞本地写入线程。进程退出 0 也可能返回失败；队列要求成功回执完整匹配本次请求标识、音频/元数据摘要和 NAS 源，才提交本地归档状态；后台调度器仍待接入。

先读 /proc/self/mountinfo，要求最长匹配为 nfs/nfs4 且源完全一致，再逐级拒绝符号链接打开目录，并验证实际 FD 的文件系统类型与挂载 ID。目标目录必须预先挂载/存在。按 UTC 日期整理，以 owner＋录音 ID 命名；不会在未挂载的同名本地目录创建文件。复制中挂载被移除时，固定 FD 仍只指向原 NFS，完成前重新验证当前挂载，失效则不确认成功。

每次尝试创建独立 .part，写完 fsync 并核对摘要后提交 WAV，再提交作为完成标记的 JSON。Linux 的 NFS 实现拒绝非零 rename 标志，因此无法依赖 RENAME_NOREPLACE；这里用完整临时文件的硬链接发布最终名称，再删除临时名称，避免覆盖未知目标。NAS 必须支持硬链接和目录 fsync，否则失败并保留本地待归档状态。[Linux NFS rename 实现](https://github.com/torvalds/linux/blob/master/fs/nfs/dir.c)

已有同名文件逐一核对大小与 SHA-256，相同则复用；冲突则失败，不能覆盖。WAV 已提交、JSON 未提交的重试只补 JSON。只清理本次创建且 inode 匹配的临时文件，不扫描清理 NAS，异常终止可能留下旧 .part；目前不提供 NAS 自动清理。支持 all-squash 的 UID 映射，不要求 NAS 上文件的 UID 等于本机录音账户。

子进程保留同 inode 的电源共享锁与单工作进程排他租约，直到复制退出。夹具的父进程也保留两把锁直到本地回执事务提交；自动后台工作进程仍未接入，不能声称产品自动补传已完成。

## 已执行的真实 NFS 验证

公开结果见 [nfs-copy-result.json](validation/recording-fixtures/nfs-copy-result.json)。在无外网、无宿主机端口映射的独立 Linux 容器中，用原生内核 NFSv4.1 挂载回环 Ganesha，34 项检查通过：

- 从仓库离线构建解码器并验证 120 个合成参数向量，生成 2.4 秒非静音 PCM WAV；复制后的 WAV/JSON 摘要一致。
- 以实际非 root UID 和 all-squash 复制；重复尝试无重复文件，WAV 单独提交后可恢复。
- 暂停真实服务器，使 hard NFS 子进程等待；本地新录音、管理员 HTTP 回放与健康检查继续，恢复同一服务器后原子进程完成。
- 等待子进程不继承数据库或实例锁，仍持有电源/单工作进程锁；复制本身没有把本地索引标成已归档。
- 在真实 NFS FD 验证后，用测试专用调度闸门暂停子进程，再 lazy unmount；继续后不确认失效挂载，也不写入下层本地目录，重新挂载后能幂等核对。
- 完全卸载时拒绝归档；未知同名最终文件保留，并且不提交完成 JSON。
- 真实远端完成、故意不提交本地确认，关闭并重开本地 Store 后用新 attempt 重试：拒绝旧回执，复用原远端 inode，正确回执把队列和索引同时标为已归档。
- 无挂载时真实复制失败，持久保存退避并保护本地文件；重开 Store 后仍等待，恢复挂载/到达重试时间后完成复制与确认。此项由夹具手动调用队列，不是自动服务测试。

## 本地持久队列

每段新录音的不可变 JSON 保存 archive_target（目录＋预期 NFS 源）。归档任务可由这个元数据重建；即使 SQLite 索引丢失或当前配置改变，也不能悄悄改用另一个 NAS。缺少固定目的地的旧待归档项保留并提示异常，不自动采用当前设置。

recording_archives 与录音索引共用本地 WAL/FULL 数据库。任务保存每次 attempt、失败次数、下次重试时间和成功回执。失败从 5 秒退避到最多 300 秒，重启保留，时钟大幅回退不会无限等待旧时间；较早失败任务在等待期间不妨碍其他任务。队列不会提交其他写入者尚未结束的事务。

成功回执必须匹配当前持久任务、不可变元数据与最新 attempt。队列和网页索引在同一事务中确认；模拟存储提交故障会一起回滚，晚到旧回执不能确认新尝试。未确认文件不能清理，已确认录音被清理时同事务删除队列行。重建索引后仍须重新核对同一个 NAS 上的文件，不凭原本存在过的状态跳过验证。

11 项 ARM64 队列单元测试覆盖目的地固定、索引重建、Store 重开、旧回执、错误摘要/源、退避、时钟回退、事务故障和本地清理。单元回执为合成数据；上述真实 NFS 夹具另测子进程实际产生的回执。

实际复制测试使用 x86_64 Linux 内核及 Ganesha 6.5-5。另有 6 项 ARM64 用户态单元测试验证无挂载、源变化、嵌套本地挂载、音频/元数据篡改和文件权限拒绝；这些不等于 ARM64 内核上的真实 NFS 挂载。Store 关闭/重开不是进程崩溃或整机重启。没有验证 Pi 5 实机、真实手台空口、自动后台补传或真实队列的内核重启恢复。

## 隔离复现

以下只能在一次性测试环境运行；容器需要挂载权限。专用空 Docker 卷相当于合成 NAS，不要绑定真实 NAS 或现役录音目录。配置参照 [Ganesha VFS 示例](https://raw.githubusercontent.com/nfs-ganesha/nfs-ganesha/next/src/config_samples/vfs.conf)。测试服务器仅位于 network none 的回环接口，不对外开放端口。

    docker build -f scripts/test-fixtures/Dockerfile.recording-nfs -t dmr-recording-nfs-test scripts/test-fixtures
    docker volume create dmr-recording-nfs-test-empty
    docker run --rm --privileged --network none --cpus 2 --memory 512m --mount type=bind,source="$PWD",target=/src,readonly --mount type=volume,source=dmr-recording-nfs-test-empty,target=/exports -e DMR_RECORDING_NFS_TEST=isolated dmr-recording-nfs-test python3 -B scripts/test-fixtures/recording-nfs-selftest.py
    docker volume rm dmr-recording-nfs-test-empty

必须使用全新空卷，核对 DMR_NFS_COPY_SELFTEST 的 passed 和全部 checks，不能只看容器退出码。脚本自己构建合成 WAV，无需外部录音文件。测试结束、容器退出后才移除这个明确命名的测试卷。若需要保存结果，可另绑定独立的 /results 目录并设置 DMR_NFS_REPORT=1；不要公开完整日志中的认证会话。

下一步接入后台单工作进程调度，验证进程崩溃、失联子进程的锁和整机重启队列恢复，之后再开放网页配置。真实 NAS 断线、ARM64 内核和 Pi 5 资源基线仍须分别记录。
