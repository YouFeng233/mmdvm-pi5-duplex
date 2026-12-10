# ARM64 内核 NFS 前置验证

结果见 [nfs-arm64-kernel-probe.json](validation/recording-fixtures/nfs-arm64-kernel-probe.json)。真实 aarch64 内核 6.18.65+rpt-rpi-v8、systemd 和 QEMU raspi4b：11 项客户机、5 项主机检查通过，正常 power down／QEMU exit 0，无容器 OOM。主机也从合成 NAS 独立核对了两个文件的完整字节。

这证明 ARM64 内核实际 NFSv4.1 挂载、项目使用的 fstatfs ABI 检查、目录 fsync、root 与非 root systemd 命名空间读写，以及卸载后底层本地目录为空。非 root 单元应用了 ProtectSystem、ProtectHome、PrivateTmp、NoNewPrivileges 和 AF_UNIX/AF_PACKET 限制。它不是 dmr-recording 的完整单元验收，不是录音队列重启、真实 Pi 5 或手台空口验收。

## 隔离方式与已知差异

测试容器 network none，无发布端口；在该网络命名空间内创建一个临时 TAP，QEMU USB 网卡只连接这个 TAP。主机端 10.77.0.1，客户机端 10.77.0.2，仅添加去合成 NFS 主机的 /32 路由，没有默认路由、不桥接、不 NAT 到局域网。TAP 的描述符关闭后设备消失。网络原理参考 [QEMU TAP 网络说明](https://www.qemu.org/docs/master/system/devices/net.html)。

实际工具是 QEMU 10.0.13。此构建没有 user 网络后端，首轮在内核启动前失败；改为上述 TAP。一次客户机启动由通用 cdc_subset 先绑定，MAC 身份检查失败；测试启动参数禁止这个错误绑定，要求 QEMU 的特定 USB VID/PID/制造商、正确的 cdc_ether/rndis_host 驱动，再显式设置测试 MAC。只在一次性 DTB 开启模拟 USB 主机，生产树莓派驱动与 DTB 没有变更。

本次仅为网络/挂载前置试验，显式屏蔽了 Netdata 和自动网络管理服务。不能据此声称重启后 Netdata 已恢复；后续完整队列重启验收必须重新包括已启用的 Netdata。早先 NIC-less 的本地录音内核重启证据与这次 NFS 前置证据分开保存，不能拼成尚未运行的组合验收。

## 隔离复现

需要已经标记的 NullController 合成测试种子 dmr-power-v1-image，内有 dmr-pi5-dev.img 和 power-test-cache/kernel；这是 [电源测试](power-management.md) 的一次性测试资料，不能直接把发布镜像或真实 TF 卡当作此种子。另需离线构建的 ARM64 解码库和合成向量目录 /tmp/dmr-arm64-fixtures。脚本检查多重测试标记、内核启动标记和 Protocol=null。

以下是 Linux shell 示例，目录均使用明确的测试路径。工具镜像基于仓库现有的 mmdvm-image-tools:qemu-profiles 构建链；不是下载任意同名公共镜像。

    docker build -f containers/Dockerfile.recording-nfs-vm -t mmdvm-image-tools:recording-nfs-vm .
    docker volume create dmr-nfs-probe-image
    docker volume create dmr-nfs-probe-export
    mkdir -p /tmp/dmr-nfs-kernel-evidence
    docker run --rm --privileged --network none --cpus 2 --memory 2g --mount type=volume,source=dmr-power-v1-image,target=/image,readonly --mount type=volume,source=dmr-nfs-probe-image,target=/output --mount type=bind,source="$PWD",target=/project,readonly --mount type=bind,source=/tmp/dmr-arm64-fixtures,target=/fixtures,readonly -e DMR_RECORDING_VM_TEST=1 mmdvm-image-tools:recording-nfs-vm sh /project/scripts/prepare-recording-nfs-test-image.sh
    docker run --name dmr-nfs-kernel-probe --privileged --network none --cpus 4 --memory 3g --mount type=volume,source=dmr-power-v1-image,target=/seed,readonly --mount type=volume,source=dmr-nfs-probe-image,target=/image --mount type=volume,source=dmr-nfs-probe-export,target=/exports --mount type=bind,source="$PWD",target=/project,readonly --mount type=bind,source=/tmp/dmr-nfs-kernel-evidence,target=/results -e DMR_NFS_VM_TEST=isolated mmdvm-image-tools:recording-nfs-vm python3 -B /project/scripts/test-fixtures/recording-nfs-kernel-runner.py

NAS 卷必须为空。runner 保留 serial.log、server.log 和 result.json；等待同一个容器，不因观察超时另开一份。检查 guest_report.passed、全部检查、QEMU 退出码、正常 power down 和无 OOM。仅退出 0 不能证明通过；日志中的报告可带 journald 前缀，collector 按完整标记提取 JSON。

公开的一步准备脚本另在新卷实际执行成功，并只读比较了其中 guest 探测脚本和 DTB，与通过测试的字节完全一致。它不允许覆盖已有输出镜像。上述网络与命名空间参数是测试基础设施，不安装到现役设备。

已保存证据并确认容器终态后，只清理这次明确命名的资源：

    docker rm dmr-nfs-kernel-probe
    docker volume rm dmr-nfs-probe-image dmr-nfs-probe-export

种子保留只读。不要对运行中的 qcow2／底盘重新挂载修改，不泛化清理用户的 Docker 卷。

## 下一步

在这个已验证的 ARM64 NFS 连接基础上，用真实 dmr-recording 单元和精确授权的合成两时隙 PTT 验证归档。之后让 NAS 未挂载时的真实 pending 队列经过管理员确认的 Web 整机重启，再确认 boot_id 变化、Web/控制/Host/Gateway/Netdata/录音服务恢复、配置/WAV/队列保持，以及重新挂载后的自动幂等补传。此项尚未执行；不能用哨兵文件或这些前置检查代替。
