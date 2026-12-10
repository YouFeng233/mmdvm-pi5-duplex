# ARM64 录音队列、Web 重启与 NFS 组合验收

[合成验收报告](validation/recording-fixtures/nfs-arm64-queue-reboot.json)：58 项客户机检查、9 项主机独立核对通过。客户机正常关机，QEMU 与容器退出 0，无 OOM。测试使用真实 aarch64 内核 6.18.65+rpt-rpi-v8、systemd、项目录音服务与 NFSv4.1；QEMU raspi4b、2 GiB、4 CPU，不是 Pi 5 物理板卡验收。

## 实际执行的流程

1. 一次性 NullController 镜像，通过管理员认证启用精确授权的 TS1 RF／TS2 NET、TG9 两路合成 PTT。真实非 root 录音单元仅有 CAP_NET_RAW，不属于特权 Web 管理组。
2. 每个时隙生成独立 2.4 秒、8 kHz、16 位单声道非静音 WAV。NAS 未挂载时真实 SQLite 归档队列为 pending；挂载点底层本地目录为空。
3. 通过 Web 准备、确认整机重启。内核 boot_id 实际变化；Web、控制、Host、Gateway、录音和已启用 Netdata 恢复，监控 HTTP 就绪后恢复凭据才报告成功。账户、配置、原始 WAV 摘要和两个真实队列 payload 均保留。
4. 重启后挂载隔离 NFS，真实服务自动补传原队列。暂停合成 NAS，再录两路 PTT；捕获、写本地 WAV、Web 健康与四段本地回放继续。NFS 写入未完成时 Web 重启准备被拒绝。
5. 恢复 NAS 后自动补传，两条旧归档 inode 不变。四份 WAV 与四份 JSON 完整，临时文件不残留、无重复，卸载后底层本地目录仍空。
6. 正常关机后，主机只读检查测试磁盘：四条本地记录与真实队列均为 archived，本地 WAV／JSON 与独立 NAS 读取的字节摘要一致。报告包含实际部署文件摘要，不把工作区当前版本冒充为已运行版本。

这轮同时覆盖真实 Netdata 恢复、真实录音单元、真实待传队列和 NFS；此前 [内核挂载前置试验](nfs-kernel-validation.md) 与无网卡本地录音重启报告仍保留各自范围。

## 资源与验收边界

第二次启动的录音服务 MemoryCurrent 为 18,345,984 字节、MemoryPeak 为 32,976,896 字节，TasksCurrent 6，NRestarts 0，累计 CPUUsageNSec 为 21,752,175,000。这是模拟器中的服务计数，不能换算成 Pi 5 录音额外 CPU 百分比。

本轮合成捕获统计收到 84 包、内核丢包 0、应用队列丢包 0。Host 的合成网络日志另报 2% packet loss；这与捕获队列统计分开记录，不能宣称实际转发零丢帧。真实 E8628i 的 TS1／TS2 可懂语音、厂商 FID、RF 双向及启用录音前后 Pi 资源和转发丢帧对比仍待验收。现役热点未部署录音、未重启。

镜像模拟重启造成系统时钟回退时，恢复接口先返回 clock_ready=false，等待时钟追上而不丢失凭据。Netdata 的 HTTP 初始化也曾慢于 unit active，接口继续等待；不会提前显示成功。

实际测试的归档模块在 c2cfefc 的“正常电源锁竞争仅推迟扫描”日志修复之前；该后续分支由 [168 项回归报告](validation/recording-fixtures/recording-power-regression.json) 的真实文件锁测试覆盖。报告保留已执行模块摘要，明确这一区别。

## 复现与清理

沿用 [前置试验](nfs-kernel-validation.md) 的本机构建工具镜像、已标记 NullController 种子和离线 ARM64 解码库／合成向量。使用全新专用镜像卷和空 NAS 卷，不得指向真实 TF 卡或现役数据目录。Linux shell 示例：

    docker volume create dmr-nfs-queue-image
    docker volume create dmr-nfs-queue-export
    mkdir -p /tmp/dmr-nfs-queue-evidence
    docker run --rm --privileged --network none --mount type=volume,source=dmr-power-v1-image,target=/image,readonly --mount type=volume,source=dmr-nfs-queue-image,target=/output --mount type=bind,source="$PWD",target=/project,readonly --mount type=bind,source=/tmp/dmr-arm64-fixtures,target=/fixtures,readonly -e DMR_RECORDING_VM_TEST=1 mmdvm-image-tools:recording-nfs-vm sh /project/scripts/prepare-recording-nfs-reboot-image.sh
    docker run --name dmr-nfs-queue-test --privileged --network none --cpus 4 --memory 3g --mount type=volume,source=dmr-power-v1-image,target=/seed,readonly --mount type=volume,source=dmr-nfs-queue-image,target=/image --mount type=volume,source=dmr-nfs-queue-export,target=/exports --mount type=bind,source="$PWD",target=/project,readonly --mount type=bind,source=/tmp/dmr-nfs-queue-evidence,target=/results -e DMR_NFS_VM_TEST=isolated mmdvm-image-tools:recording-nfs-vm python3 -B /project/scripts/test-fixtures/recording-nfs-reboot-runner.py

网络只有容器内部临时 TAP、10.77.0.1 的合成 NAS 与 10.77.0.2 的客户机，无默认路由、不 NAT、无发布端口。暂停／恢复控制接口只在该隔离网络中接受固定客户机和测试标记，不能执行任意命令。客户机脚本在所有诊断、写入和关机清理前检查测试标记；未标记环境直接退出，另有回归测试。

等待同一个容器完成，不因观察超时另开一轮。确认 guest_report.passed、所有检查、正常 power down、QEMU／容器退出码及无 OOM；独立核对 NAS 的四对文件。镜像准备时检查并规范化客户机 shebang 为 LF，避免 Windows CRLF 导致启动执行失败。公开的一步准备脚本另在新卷实际执行成功，5 项只读核对通过：五个测试标记、NullController、已安装脚本字节、LF／编译检查及与成功轮一致的 DTB。该准备副本未另跑第二次内核启动。

保存证据且确认容器终态后，仅清理明确命名的本轮资源；不清理种子，不用泛化 prune：

    docker rm dmr-nfs-queue-test
    docker volume rm dmr-nfs-queue-image dmr-nfs-queue-export

## 历史失败与后续工作

成功前保留了七次失败记录：worker 在业务检查前失败但当时缺少锁细节、CRLF shebang、准备后确认遇忙、合成发送器出现 1.581 秒空隙、英文 busy 未被夹具识别、电台健康预检拒绝，以及一次未在成功轮复现的控制服务通用错误。已修复可证明的夹具和互锁问题并补诊断；没有放宽 1.5 秒断流、2.4 秒 WAV、3 秒健康新鲜度或连续空闲要求。夹具只在明确预检失败且已退出、证明未提交系统重启时模拟新的管理员确认；结果未知的重启不重发。

仍需处理 300 秒段落上限、核对实际手台 FID，补齐签名更新包中的解码库、许可和安装／回退流程，再做物理设备验收。用户要求的版本更新功能在这些录音与归档阶段之后研究；Stable／Dev 两个渠道保持独立，不改已发布 v0.1.0 镜像。
