# NFS 归档开发：复制层已验证，应用队列尚未接入

当前不是可用的完整归档版本。生产配置仍拒绝启用 NFS；没有修改现役热点。已实现并验证独立子进程复制一段完成的 WAV＋JSON。持久队列、自动调度/退避、网页配置及真实队列整机重启恢复是下一阶段。

## 复制边界

录音必须属于本项目、已经完成且明确要求归档。子进程接收封存请求和只读音频 FD，校验 PCM WAV、完整摘要与元数据；不继承 SQLite、录音实例锁或转发接口。NAS I/O 全部在子进程，不能阻塞本地写入线程。进程退出 0 也可能返回失败；未来调度器必须验证成功回执和本次请求标识，才可提交本地归档状态。

先读 /proc/self/mountinfo，要求最长匹配为 nfs/nfs4 且源完全一致，再逐级拒绝符号链接打开目录，并验证实际 FD 的文件系统类型与挂载 ID。目标目录必须预先挂载/存在。按 UTC 日期整理，以 owner＋录音 ID 命名；不会在未挂载的同名本地目录创建文件。复制中挂载被移除时，固定 FD 仍只指向原 NFS，完成前重新验证当前挂载，失效则不确认成功。

每次尝试创建独立 .part，写完 fsync 并核对摘要后提交 WAV，再提交作为完成标记的 JSON。Linux 的 NFS 实现拒绝非零 rename 标志，因此无法依赖 RENAME_NOREPLACE；这里用完整临时文件的硬链接发布最终名称，再删除临时名称，避免覆盖未知目标。NAS 必须支持硬链接和目录 fsync，否则失败并保留本地待归档状态。[Linux NFS rename 实现](https://github.com/torvalds/linux/blob/master/fs/nfs/dir.c)

已有同名文件逐一核对大小与 SHA-256，相同则复用；冲突则失败，不能覆盖。WAV 已提交、JSON 未提交的重试只补 JSON。只清理本次创建且 inode 匹配的临时文件，不扫描清理 NAS，异常终止可能留下旧 .part；目前不提供 NAS 自动清理。支持 all-squash 的 UID 映射，不要求 NAS 上文件的 UID 等于本机录音账户。

子进程保留同 inode 的电源共享锁与单工作进程排他租约，直到复制退出。当前仅验证这个进程边界；应用父进程的持久队列和回执事务尚未实现，不能声称自动补传已完成。

## 已执行的真实 NFS 验证

公开结果见 [nfs-copy-result.json](validation/recording-fixtures/nfs-copy-result.json)。在无外网、无宿主机端口映射的独立 Linux 容器中，用原生内核 NFSv4.1 挂载回环 Ganesha，27 项检查通过：

- 从仓库离线构建解码器并验证 120 个合成参数向量，生成 2.4 秒非静音 PCM WAV；复制后的 WAV/JSON 摘要一致。
- 以实际非 root UID 和 all-squash 复制；重复尝试无重复文件，WAV 单独提交后可恢复。
- 暂停真实服务器，使 hard NFS 子进程等待；本地新录音、管理员 HTTP 回放与健康检查继续，恢复同一服务器后原子进程完成。
- 等待子进程不继承数据库或实例锁，仍持有电源/单工作进程锁；复制本身没有把本地索引标成已归档。
- 在真实 NFS FD 验证后，用测试专用调度闸门暂停子进程，再 lazy unmount；继续后不确认失效挂载，也不写入下层本地目录，重新挂载后能幂等核对。
- 完全卸载时拒绝归档；未知同名最终文件保留，并且不提交完成 JSON。

实际复制测试使用 x86_64 Linux 内核及 Ganesha 6.5-5。另有 5 项 ARM64 用户态单元测试验证无挂载、源变化、嵌套本地挂载、音频/元数据篡改和文件权限拒绝；这些不等于 ARM64 内核上的真实 NFS 挂载。没有验证 Pi 5 实机、真实手台空口、自动队列补传或队列重启恢复。

## 隔离复现

以下只能在一次性测试环境运行；容器需要挂载权限。专用空 Docker 卷相当于合成 NAS，不要绑定真实 NAS 或现役录音目录。配置参照 [Ganesha VFS 示例](https://raw.githubusercontent.com/nfs-ganesha/nfs-ganesha/next/src/config_samples/vfs.conf)。测试服务器仅位于 network none 的回环接口，不对外开放端口。

    docker build -f scripts/test-fixtures/Dockerfile.recording-nfs -t dmr-recording-nfs-test scripts/test-fixtures
    docker volume create dmr-recording-nfs-test-empty
    docker run --rm --privileged --network none --cpus 2 --memory 512m --mount type=bind,source="$PWD",target=/src,readonly --mount type=volume,source=dmr-recording-nfs-test-empty,target=/exports -e DMR_RECORDING_NFS_TEST=isolated dmr-recording-nfs-test python3 -B scripts/test-fixtures/recording-nfs-selftest.py
    docker volume rm dmr-recording-nfs-test-empty

必须使用全新空卷，核对 DMR_NFS_COPY_SELFTEST 的 passed 和全部 checks，不能只看容器退出码。脚本自己构建合成 WAV，无需外部录音文件。测试结束、容器退出后才移除这个明确命名的测试卷。若需要保存结果，可另绑定独立的 /results 目录并设置 DMR_NFS_REPORT=1；不要公开完整日志中的认证会话。

下一步接入本地持久队列，验证失败退避、进程崩溃/远端提交后本地未确认的重试、重启恢复及默认关闭配置，再考虑网页启用。真实 NAS 断线、ARM64 内核和 Pi 5 资源基线仍须分别记录。
