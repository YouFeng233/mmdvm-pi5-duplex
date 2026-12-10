# Pi 5 默认关闭的录音组件：实机安装与空闲基线

现役0.1.2-dev.6／应用序号9、独立运行时序号2上，已执行已签名包内的可选录音安装器。服务已安装并登记开机启动，但语音采集保持关闭、授权信道为空、NFS关闭。实际 Pi 没有重启，本报告不把 enable 状态当成已通过开机恢复验收。

## 安装与进程

安装在维护锁下检查首次安装、签名安装器摘要、系统／应用接口和默认配置，创建专用无登录 dmr-recorder 账户、固定单元、临时文件规则和项目私有目录。没有接管原有非项目目录。没有生成 recording.json 文件；加载器采用已验默认值：本地 /var/lib/dmr-recordings、256 MB、7天保留、256 MiB剩余空间保护、空授权、NFS关闭。

实际进程非 root，唯一有效能力为 CAP_NET_RAW，NoNewPrivileges 开启。关闭采集时未打开 AF_PACKET 套接字，也未加载解码库。RPC ready，capture_ready=false，活动写入、待处理帧、完成录音和待归档均为0；网页账户以自身 UID 成功读取 RPC。管理器报告可配置、无告警。

安装后原始完整 systemd 属性字典因 daemon-reload 的依赖顺序变化而不相等，初版私有检查因此退出。独立核对显示差异仅为 Requires/Wants 的集合顺序，以及恢复单元正常增加 dmr-recording.service 的 RequiredBy。现有服务 PID／InvocationID／重启计数及启动标识均未变；未重复安装或重启其他服务。

## 资源实测

以下为采集关闭、空目录时一次5秒样本，不代表双时隙解码、浏览器回放或NFS工作开销：

| 项目 | 实测 |
| --- | --- |
| CPU | 约单核0.0204%，设备共4逻辑核 |
| 内存 PSS / RSS | 18235 / 29616 KiB |
| 任务数 / 上限 | 4 / 24 |
| CPU内核配额 | cpu.max = 50000 100000，即半个核心 |
| 本地可用空间 | 约21.06 GB |
| 温度 / 风扇 | 43°C / 10653 RPM |

CPU权重25、IO权重10、Nice=10。配置为 MemoryHigh=96 MiB／MemoryMax=128 MiB，但当前 cgroup.controllers 只有 cpuset、cpu、io、pids，服务没有 memory.max／memory.high／memory.current；因此内存硬限额**没有生效**，不能用 systemctl 配置值代替执行证明。没有修改启动参数或重启现役。后续开销对比应继续采样 PSS、可用内存和真实转发丢帧。

## 故障隔离与网页边界

只停止空闲录音服务，验证 RPC 离线、管理器显示未就绪／告警，但 Web health 正常，Host/Gateway、管理、Netdata、OLED和启动标识保持。再启动固定准备单元恢复服务；项目身份、配置和零录音状态保持，采集仍关闭。这是停止／恢复测试，不是 SIGKILL、突然断电或实机整机重启。

未登录 GET /api/recordings、GET/POST /api/recording/settings 均401。/recordings 与 /settings/recording 返回不含录音数据的静态页面壳；仅页面壳200不代表登录、视觉或回放验收。网页 UID RPC 已测，真实管理员登录后页面渲染和听音仍需单独检查。[机器可读记录](recording-fixtures/recording-component-pi-live.json)。

## 使用、启停与待验收项

登录管理员后可访问 /settings/recording 配置、/recordings 查看通话记录。当前没有授权信道，不自动开启采集。保持服务运行而在网页关闭录音，可以继续提供已有录音的回放；直接停止整个组件会让回放 RPC 离线。

临时停止组件用 sudo systemctl stop dmr-recording.service；恢复用 sudo systemctl start dmr-recording-prepare.service。完整取消开机启动用 sudo systemctl disable --now dmr-recording.service。以上只操作录音单元，不删除本地目录、索引、JSON、WAV或队列。现役未测试组件卸载或旧应用回退，不应直接复制旧程序覆盖已签名应用。

下一步必须先明确授权信道，再用 E8628i 分别在TS1／TS2产生真实 PTT，核对可懂人声、每次PTT分段、方向和ID、浏览器回放及开销／丢帧。先本地，后容量／过期，再NFS；32 GB卡不能预分配50 GB，当前只用256 MB额度。NFS保持关闭，不写入或清理NAS。真实 Pi 重启未获本阶段授权，相关恢复仅有另行记录的隔离内核证据。
