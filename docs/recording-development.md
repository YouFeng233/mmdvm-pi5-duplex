# 本地录音开发进度

录音与回放在 dev.8 公开发布时完成下列验收。后续版本见[开发交接](CODEX_HANDOFF.md)。实际网络下行WAV、管理员浏览器筛选/回放、联系人显示及自然容量清理已验证，用户试听确认网络录音清晰。用户已确认 TS2 上行和录音正常。TS1 按用户意见暂按正常使用，未实发。详见[手台实测和 Pi 隔离对照](validation/recording-pi-paired.md)。现役 NFS 关闭。操作见[配置、启停与回退](recording-operations.md)，最新范围见[验收核对表](validation/goal-acceptance-status.md)。下文历史阶段报告保留原验证范围，不把旧“未启用/未发布”描述当作现状。

## 数据链路与明文边界

固定 ISC mbelib AMBE+2 2450 解码器子集结合既有 MIT FEC，每个 72-bit 空口语音帧产生 160 个 8 kHz、单声道、16-bit PCM 样本。每个 PTT 使用独立预测状态；Python 串行调用上游进程级随机数发生器。检测到不可纠正的 C0 错误输出静音。

33-byte DMR burst 拆出三个语音帧，跳过中间 48-bit 信令。只接收 lo 上固定 Host/Gateway 端口对的 IPv4 DMRD 报文；内核 BPF 检查地址、端口、长度、魔数和 PACKET_OUTGOING，去掉 loopback 接收副本。不代理、发送、修改原流，也不开 UART。

PTT 按时隙、方向、stream ID、源/目标及组呼/私呼区分，最多四路，不混音。授权必须精确指定时隙、目标、组呼/私呼和 RF/NET，空列表不录音。缺少有效完整 LC 呼叫头不做 late-entry 猜测；BPTC、RS、标准 FID/FLCO/options 和 ID 一致才接受明文头。非标准厂商、加密/保护头、PI 头或含隐私/损坏 EMB 的段落不交付。不尝试解密。信令目前严格拒绝损坏，不做信令纠错，弱信号可能跳过整次 PTT。当前只接受 FID=0 的标准明文头；实际 E8628i 的厂商头兼容性仍需验证，不能把合成标准头当成 Motorola 验收。每段暂有 300 秒安全上限，超过上限的同一 PTT 不继续录；放宽上限或与 Host 超时设置联动仍待处理。

## 持久 WAV、JSON 与索引

RecordingStore 只采用专属、私有、受控父目录下的目录；非空且无项目标记的目录不会被接管。每次 PTT 的 WAV 与 JSON 先写私有暂存区，完成后 fsync、以目录整体改名，再提交 SQLite WAL 索引。元数据包含时间、时长、TS1/TS2、RF/NET、源/目标、组呼/私呼以及丢包/纠错计数；回放只列已完成项。

崩溃发生在完成文件对与索引提交之间时，从项目标记、元数据和 WAV 摘要恢复索引。尚未完成的 PTT 仅私有保留，不自动转成可回放/归档录音。这样即使磁盘错误阻止了隐私中止标记的写入，旧 PCM 也不会在恢复时被误发布。

写入期间持有共享 /run/lock/dmr-recording-writes.lock；电源守卫使用同一文件的独占锁。power_ready 还要求经对端身份校验的实时 Unix 状态明确证明无活动写入、无待处理帧和后台 I/O；缺失、离线或未知不视为空闲。独立采集服务已使用此锁；NFS 复制和本地队列事务已验证，后台调度已接入；归档队列与已启用 Netdata 的整机重启组合验收现已单独通过，见 [NFS 重启验证](nfs-reboot-validation.md)。

## 独立服务与配置

录音在独立的 dmr-recorder 无登录账户下运行，只有 CAP_NET_RAW；不加入管理员控制套接字所在的 dmr-dashboard 组。原始包采集、有限队列、解码写盘和维护不进入 Host/Gateway 进程。采集或解码失败只影响录音，空闲关闭时不打开 raw socket 或解码器。

只读 RPC 的运行目录使用 recorder 所有者、dashboard 组和 SGID，让套接字继承网页组；SO_PEERCRED 仍校验 root/网页 UID。独立非 root 进程实测不能修改 root 配置、不能连接管理控制套接字，网页 UID 可以读取授权回放 FD。

服务配置 Nice=10、CPUQuota=50%（半个核心）、CPUWeight=25、IOWeight=10、MemoryHigh=96M、MemoryMax=128M、TasksMax=24。配置值不代表 Pi 的内存 cgroup 已可用；需在实际系统服务验证资源限制及基线。

管理员单独页面 /settings/recording 沿用管理员会话、CSRF 和 Origin 校验。默认关闭、授权列表为空，必须精确添加信道。配置变更持维护锁和录音独占锁；正在录音、队列未清空或状态未知时拒绝变更。只准备/重启录音组件，不重启 MMDVM 或 Gateway。保存结果未知时跟踪实际状态，不自动重复提交；轮询保留未保存编辑。

配置文件 /etc/mmdvm-dmr/recording.json 为 root:dmr-recorder 0640。以下为出厂默认值，不是现役已启用的配置：

| 字段 | 默认值／语义 |
| --- | --- |
| enabled | false |
| directory | /var/lib/dmr-recordings，专属本地目录 |
| limit_bytes | 256000000，256 MB 小额度测试；支持 50000000000，不预分配 |
| retention_days | 7；0 关闭按天清理 |
| min_free_bytes | 268435456，保留 256 MiB 可用空间 |
| channels | []；每项指定 slot、target、private、direction |
| nfs_enabled | false；可选功能，现役保持关闭 |
| nfs_directory | /mnt/nas/dmr-recordings；须为预先挂载的 NFS 目录 |
| nfs_source | 空；启用前填写实际挂载的预期来源 |
| previous | 内部注册的历史目录与项目身份，网页不能自行填写 |

目标目录仅允许受控父目录下的专属本地文件系统；NFS/CIFS 不可冒充本地目录。切换目录后保留旧录音索引和回放，历史目录缺失时暂停新录音，不创建同名空目录抵消历史容量。

## 容量、保留期与中断恢复

先清理过期且可清理的完成项，再按最旧完成项回收容量。每轮最多 16 项并设时间预算；不删除未完成、外来文件或未确认归档项。即使未来关闭归档，已有未确认项也不会变成可静默删除项。

清理先把项目已完成文件对移到私有清理日志目录，提交索引删除后再删文件。崩溃可恢复；遇到待归档项则恢复原位置。索引已删但文件清理失败时仍计入实际容量，不能腾出虚假的录音额度。

新 PTT 预留当前 300 秒上限所需的逻辑空间，计入活动段和未完成残留；不会实际预分配文件。可用空间过低、容量不足或历史容量未知时暂停新录音并在状态中提示，电台收发继续。不会为新录音删除未确认归档项。

## 管理员网页回放

/recordings 沿用现有管理员登录。未认证用户不能读取列表、状态或音频。支持时间、时隙、目标 ID/TG 筛选和游标分页，显示本地空间与归档状态。音频通过只读本机 Unix RPC 传递文件描述符，网页不接收文件路径。

WAV 支持单段 HTTP Range、HEAD 与拖动定位。最多两个流，按 64 KiB 块读取，不把整段音频或文件系统路径通过控制 JSON 发送。RPC 校验 SO_PEERCRED，限制请求大小、线程和只读操作；没有删除、执行命令或转发入口。录音组件离线时管理页和电台状态仍正常。

保留深灰表头、灰色表格、粗体和局部状态的设计；播放器只在选择录音后显示。中英文以及 800×480 下的页面宽度经过真实浏览器检查。八百像素的管理页可滚动，主 Caller 屏幕模式的布局不变。

## 已完成的隔离验证

- 原生 C：固定 Host 独立交织表和 mbelib 独立 FEC 路径，对比 120 组参数与 PCM，另测 ABI 边界及四个 C0 错误静音。
- 固定 Host 编码器生成 8 组完整 LC、128 组 EMB，检查全部 EMB 单比特损坏和 LC 受保护位损坏。夹具只包含合成 ID。
- 当前 127 项录音与打包 Python 测试通过：实际 UDP → tap → 两时隙分段 → 原生解码 → 真实持久层 WAV/JSON → 索引；实际 Unix FD 与 HTTP 认证、筛选、Range；进程退出、提交/改名/磁盘失败和电源共享锁；独立服务、容量清理、目录历史、配置事务、管理员 HTTP、安装器及非 root 权限边界。
- 2 项语言构建、17 项 HTTP、30 项电源回归通过。
- 26 项真实静音无头 Edge 检查通过：匿名隔离、50→52 条分页、时隙/TG 筛选、2.4 秒音频实际播放、拖动定位、中英文、桌面/800×480 页面宽度，电源动态错误翻译；默认关闭/空授权、50 GB 与关闭按天清理、保存响应丢失后不重复 POST、轮询保留编辑、忙时禁用保存；NFS 默认关闭/来源必填、目的地保存/停用、归档忙碌与暂停/旧进程/失败/未知状态、小屏表单宽度与粗体。
- 隔离原生 Linux 另测 2000 个合成包时 tap 队列溢出，原 UDP 收齐。ARM64 用户态 QEMU 不支持 PACKET_STATISTICS，明确返回未知，不能称 ARM 内核零丢包。

上述 Python 安装器和配置事务测试中的 systemctl 调用使用模拟器；另行运行的真实 ARM64 内核 VM 已证明实际安装、非 root/CAP_NET_RAW 采集、两时隙 WAV、停止组件时 Web/核心进程正常、重启组件后索引可回放。此前无网卡本地录音 VM 已通过实际整机重启恢复：启动标识变化、六个服务恢复、原管理员登录、配置及两段 WAV 的摘要/索引保持一致，控制服务 NRestarts=0。该历史报告不证明 NFS 队列恢复或 Pi 5 实机空口；后续真实队列／NFS 组合结果另见 [组合验收](nfs-reboot-validation.md)。非 root 测试实际运行独立 ARM64 用户态进程和 raw tap；浏览器配置后端则为内存夹具，不能代替生产管理员配置事务测试。当前 4 项真实独立控制进程测试验证断开连接、已接受操作及意外异常。此前的 168 项 Python 回归报告保留历史范围；离线打包阶段增加原生打包测试并通过 121 项；新增维护暂停、安装门槛和防护后，当前全部 127 项录音／打包测试通过。26 项既有浏览器检查保持独立证据。

样本为合成 voiced 参数，能形成非静音 WAV，不代表人声可懂度、真实手台或 Pi 5 空口验收。浏览器截图明确带 SYNTHETIC 标识；磁盘数字也为合成值。所有现役设备报告单独保留，不在这些公开证据中。

语言构建同时修复了既有内联词条被重新生成脚本丢弃的问题：保留全部 532 个原有效词条，并补录音文本；后续检测到未合并的内联词条将拒绝覆盖。电源页动态翻译沿用正确的 DMRi18n 名称。

## 真实 systemd 阶段验证

一次性 QEMU raspi4b 客户机使用真实 ARM64 内核、systemd 和现有 NullController 核心，无外部网卡；不是 Pi 5 硬件仿真。脚本 scripts/recording-boot-selftest.py 仅在三个测试镜像标记齐全、无物理 UART 且网络仅有 lo 时运行，实际经过管理员 HTTP 配置和只读回放。

实际测试发现并修正了两处容器测试遗漏：
- 根准备单元的 RestrictSUIDSGID=true 会阻止所需 SGID 目录设置。仅固定准备单元允许该设置，非 root 录音服务仍保留限制。
- 生产服务停止会删除套接字；RPC 原先把这个 FileNotFoundError 误报成缺少 WAV 的 404。现在服务离线为 503，真正不存在的录音仍为 404。

此前本地录音重启证据见 validation/recording-fixtures/systemd-progress.json。41 项客户机检查及 5 项主机检查通过，含真实内核重启、恢复凭据、六服务就绪、配置与 WAV 摘要/索引保持一致；模拟器有序关机并退出 0，无容器 OOM。84 个合成输入包在本次录音链路中无队列/内核采集丢包，不能据此声称真实空口零丢包。

此前还有一轮两段均只收到 35 个语音 burst、2.1 秒、timeout 结束，原因仍未证实；后两次诊断运行最大发包间隔均远低于 1.5 秒，完整录到 40 个 burst／2.4 秒，未放宽生产超时或验收标准。历史失败继续保留在报告，待实机负载和手台测试核查。

重启恢复又发现并修复两处问题：控制客户端超时断开后，回写响应的 BrokenPipeError 不再终止控制服务，也不重做已接受写入；短暂服务探针失败及重启后的时钟回退保留恢复凭据并显示等待。服务状态改为一次有界查询，只有真实无效/过期凭据才返回终态 400，其余控制暂不可用返回 503；启动检查仍须全部通过才报成功。

## 构建和复现

Linux 离线编译：

    python3 scripts/build-recording-decoder.py --output /tmp/dmr-audio-build

该命令只编译，不安装、不抓包、不启用信道。逐文件验证 vendored 源码摘要，无在线下载；通用 ARM64 目标实测通过。来源和许可见 native/recording/README.md。

完整原生/抓包测试应在无外部网络的容器或隔离 VM，不能在现役热点运行合成发包。设置 PYTHONPATH=dashboard:tests、DMR_CAPTURE_TEST=isolated、DMR_AUDIO_LIBRARY=构建库路径、DMR_AUDIO_VECTORS=原生 recording-decoder-test.c 产生的 120 帧合成文件：

    python3 -B -m unittest discover -s tests -p 'test_recording*.py' -v

测试编码器及参考来源摘要在 scripts/test-fixtures/recording-*.c/cpp 和 recording-signals.json。浏览器夹具只用于本地合成数据：

    DMR_RECORDING_UI_FIXTURE=1 python3 scripts/test-fixtures/recording-web-fixture.py --wav /tmp/dmr-audio-build/synthetic-voice.wav --port 18791
    python3 scripts/test-recording-browser.py --edge /path/to/edge --output /tmp/recording-browser --url http://127.0.0.1:18791

若用容器，仅把宿主机 127.0.0.1 端口映射到夹具端口。夹具固定合成账号和语音，没有 modem、BrandMeister、MQTT 或系统操作。生产不会安装夹具。完整权限测试还需 DMR_RECORDING_PRIVILEGE_TEST=isolated、root 隔离容器及 setpriv；其子进程会自行降权，不可在现役热点运行。

## 测试设备安装、启停和回退边界

以下仅供隔离测试镜像集成，现役 Pi 不执行。[离线打包](recording-packaging.md) 已把验证后的 ARM64 库、对应源码／许可及匹配安装脚本整理到同一应用树；当前仍不是可直接网页安装的正式录音包。隔离镜像先将完整应用目录部署到 /opt/dmr-dashboard；确认测试镜像的 /etc/dmr-headless-image 标记和原有应用恢复服务后，root 运行仓库脚本：

    python3 scripts/install-recording-component.py

脚本创建专用账户、同 inode 写锁及固定 unit/tmpfiles，准备本地目录并启用录音服务开机启动；保留现有录音开关，不启停 Host/Gateway。未知 unit 内容会拒绝覆盖。首次安装默认无授权，不抓包；后续只在网页明确授权测试信道。

只查看或关闭独立组件的命令如下；已有实际 systemd 停启、本地录音重启及真实 NFS 队列跨重启恢复的独立证据：

    systemctl status dmr-recording.service
    journalctl -u dmr-recording.service
    systemctl disable --now dmr-recording.service

重新启用使用已安装的固定准备单元和开机服务：

    systemctl start dmr-recording-prepare.service
    systemctl enable dmr-recording.service

关闭组件会使回放 RPC 离线，网页仍可管理电台；不会删除 WAV、JSON、索引或配置。回退应用版本前先停止录音组件并保留数据和配置，不能让旧应用加载不匹配的解码库。[维护协调源码及文件事务检查](recording-maintenance.md) 已加入，但真实 systemd 更新／回退及 unit 版本迁移仍待验证，不要用这些命令修改现役 Pi。

## 尚未完成

NFS 独立复制层已通过 62 项真实内核挂载/断线、队列、后台进程异常退出和完整 Runtime 验证，另有 6 项 ARM64 拒绝边界和 11 项持久队列测试，见 [NFS 开发记录](nfs-development.md)。持久队列与自动后台补传已接入；网页 NFS 配置已接入；ARM64 内核真实队列的 Web 整机重启、已启用 Netdata 恢复和 NFS 断线补传组合验收已通过 58 项客户机与 9 项主机核对，见 [组合验收](nfs-reboot-validation.md)；解码库、许可、源码及组件安装脚本的离线打包和测试密钥签名已完成，见 [打包验证](recording-packaging.md)；维护协调源码及隔离文件事务已实现，见 [维护记录](recording-maintenance.md)；真实 systemd 下的安装／回退集成仍待验证。需要处理 300 秒段落上限及核对实际手台 FID 兼容性。

本地回放完成后继续 NFS：校验真实挂载、禁止同名本地目录回退、WAV+JSON 临时复制和提交、持久队列、断线本地继续与恢复补传、不重复归档、不清理 NAS。NFS 默认关闭，开发后端需显式填写来源和目录；网页控件已接入；本提交不作为已完成实机验收的归档版本发布。

原计划用 E8628i 在两个时隙分别实发。后续完成了 TS2 现场核验，用户免去 TS1 实发。CPU、内存、磁盘、温度、风扇和转发对照使用同一台 Pi 上的隔离测试流量。

版本更新功能按用户要求最后研究，包含 Stable/Dev、在线/本地包、平台识别、配置保留/恢复及小版本系统更新。已发布的 v0.1.0 镜像不改写。本轮没有对现役 Pi 启用录音、重启热点或改写板载固件。


## dev.6 组件安装时的状态

现役dev.6已安装可选组件，服务空闲运行、默认采集关闭、授权为空、NFS关闭。已核对非root／唯一CAP_NET_RAW、关闭时零抓包套接字、网页UID的只读RPC、半核CPU及24任务限制，完成只停录音的离线／恢复测试，原无线和其他服务实例保持。当前内存cgroup未启用，96/128 MiB限制只是配置，尚未生效；已留PSS基线。[实机安装与范围](validation/recording-component-pi-live.md)覆盖此前“组件未安装”的历史状态，不代替真实手台录音及浏览器听音验收。


当前验收范围和后续启用状态见[验收状态核对表](validation/goal-acceptance-status.md)。


## 显式授权所有 Talkgroup（dev.7）

用户已明确允许所有组呼Talkgroup录音。dev.7支持在授权信道的目标填字符串 *，它仅匹配该时隙／方向的所有组呼目标；四项分别配置TS1/TS2与RF/NET即可覆盖全部组呼。默认仍关闭、无授权；私呼必须指定具体ID，加密／受保护或无法证明明文的信令继续拒绝，不解密。PTT元数据保存实际数字目标，不把通配符写成TG。47项ARM64授权、分段、隐私、容量和配置事务回归通过，见[测试摘要](validation/recording-fixtures/all-talkgroups-arm64.json)。现役部署和启用将另记实测，不据此宣称已开始录音。


## 用户授权与现役状态更新

用户已明确允许所有Talkgroup，现役dev.7已启用TS1/TS2 × RF/NET四项所有组呼授权，实际网络组呼WAV已生成并验证格式；此前未授权／采集关闭状态是历史。NFS仍关闭，私呼及加密边界保持；真实手台PTT及人工听音仍未验收。见[最新实机记录](validation/all-talkgroups-pi-live.md)。


## 回放联系人与紧凑字号（dev.8）

回放页正文／表格采用约15px，呼号16px、姓名或联系人别名14px、DMR ID12px；修改仅作用于回放页，不改变Caller屏幕和其他设置页。来源栏和播放器标题显示本地联系人资料中的呼号及姓名／别名，数字ID始终保留。资料在管理员读取列表时批量查本地只读数据库，不改WAV或原始元数据；联系人库离线或查无资料时继续使用ID。最多100项／单次连接、短查询超时，录音和音频路径不做联系人查询。[19项ARM64和模拟DOM检查](validation/recording-fixtures/recording-contacts-arm64.json)覆盖认证、更新替换、缺失回退、原有Range和纯文本显示；不是实际浏览器视觉验收。


上述dev.8已实际热更新；50条实录样本中49条解析出本地呼号及联系人姓名／别名，数字ID保留，未知资料回退ID。362签名文件、实际新资源和原录音配置已核对，实际浏览器视觉、筛选、播放及用户网络试听已在后续验证。[现役记录](validation/recording-contacts-pi-live.md)。
