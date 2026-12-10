# 录音服务的应用维护与恢复

真实 ARM64 内核与 systemd 下的[维护验收报告](validation/recording-fixtures/recording-maintenance-systemd.json)已通过：实际冻结入口执行成功升级、候选健康失败回退、维护主进程 SIGKILL 后的 OnFailure 恢复，以及真实总线引用和停止后的启动次数限制检查。两段合成 WAV、两条未挂载 NFS 的待传记录及 Host／Gateway 实例均保留。该结果属于隔离克隆，尚未部署现役 Pi，不代表 E8628i 真实空口或可懂语音验收。

[旧 ARM64 用户态报告](validation/recording-fixtures/recording-maintenance-arm64.json)保留当时的源码摘要和模拟 systemd 范围，其中“真实 systemd 未验”是历史状态。本轮实际执行服务启停，不能与用户态协议测试合并计作同一种证明。[此前 NFS 队列跨内核重启](nfs-reboot-validation.md)仍是独立的挂载、断线、补传与重启检查。

## 维护顺序

协调器仍冻结在原来的独立维护目录，模块清单没有新增文件。只有新离线出厂流程产生的、摘要完全匹配并声明 recording_maintenance_schema=1 的运行时，才允许安装录音组件；应用还须声明匹配的 recording-interface.json。普通应用包不能自行改写冻结运行时。当前支持是应用维护；系统软件包维护的录音协调、真实现役运行时的独立升级方案仍待完成，不要直接在旧运行时执行新录音安装命令。

没有录音组件的设备继续使用原有服务集合。发现已安装录音组件时，协调器核对固定 unit 文件、实际加载路径、运行用户、命令、无 drop-in 及已重载状态，再读取经 Unix peer UID 校验的录音状态。持有录音独占写锁时，必须明确 ready、零活动写入、零排队帧、无后台 I/O；未知或繁忙都在创建维护任务和停止服务前拒绝。旧归档子进程仍持有共享锁时不会为了更新强行停止它。

维护任务记录原服务状态、录音开机策略和配置摘要；不迁移或删除本地录音目录、JSON、索引、归档队列或 NAS 文件。候选应用必须声明兼容 RPC／本地索引／解码 ABI／归档暂停接口，并含匹配摘要的 ARM64 共享库构建记录。运行中的录音组件不能被无兼容声明或错误架构的候选替换。

停止录音服务后才切换应用树。恢复时复用原固定准备服务，恢复原有活动状态；原本停止的组件不会被意外启动，也不会改变 enable/disable 策略。提交前等待录音 ready 且配置摘要一致；失败则走原持久事务恢复旧应用与服务。开机恢复保持原 boot policy，由 systemd 在 sysinit 之后正常启动组件，不在早期恢复单元里造成依赖循环。

## 归档暂停的持久性

在录音写锁保护下创建 root 专属 /run/lock/dmr-recording-maintenance.json，再停止组件。新归档监督器遇到此标记会暂停新补传，本地录音和回放代码不受此标记阻塞。已经在写的归档仍由原共享锁保护；不会取消它或把它报告为空闲。

这样，在恢复新录音服务、等待应用健康检查期间，不会抢先启动 NFS 补传并拖住失败回退。暂停标记比维护进程寿命更长；维护进程异常退出后仍暂停归档。完成结果、维护任务删除均落盘后才解除暂停；若在删任务后进程退出，下一次恢复只有在 last-result.json 的维护 ID 完全匹配时才清理遗留暂停。未知或不匹配标记保留，不静默删除。标记位于 /run，内核重启后由先于应用的持久任务恢复决定正确应用，再按 boot policy 启动录音服务。

监督器沿用原待传队列及四个归档子进程 FD，没有另开 NAS 写入路径。网页复用已有的双语“归档已暂停，待传录音保留”提示。非法暂停文件使状态变成未确认／繁忙，仍保留本地资料。

## 已执行的检查

- 127 项 ARM64 录音／打包回归全部通过，无跳过；包含真实非 root CAP_NET_RAW 进程测试、维护暂停和残缺包拒绝。
- 相关维护、电源、HTTP 和控制检查共 106 项，初轮 105 项通过，1 项发现已有工作区 shell 文件 CRLF；恢复仓库要求的 LF 后，该失败项与三个 VM 防护复查共 4 项通过。报告保留该失败历史，不将跳过或失败计为通过。
- 当前 21 项录音维护检查使用真实签名包和临时目录事务，并保存真实 pending SQLite 条目、WAV/JSON 摘要，覆盖成功、失败回退、进程中断、开机恢复、原本停止的组件、错误候选、忙锁及未知暂停标记。Unix 检查实际验证 peer UID 和接收 FD 的关闭；预期 UID 在该协议夹具中为测试进程身份，不是实际 systemd 录音账号验收。
- 路径检查支持 root 所有且带 sticky bit 的 1777 系统锁目录，拒绝非 sticky 的普通可写目录；这项调整后，现有更新 worker 与录音维护模块共 44 项重检全部通过，无跳过。
- 只读克隆种子实际准备成功，冻结元数据声明支持，13 个冻结文件全部摘要一致，新 worker 与源码相符，信任配置保持原字节。该准备不是内核启动，更不是实际 systemd 维护事务。

## 隔离镜像准备

scripts/prepare-recording-test-image.sh 仍只接受一次性 NullController 种子克隆。新 refresh-recording-runtime.py 只允许 Linux 已挂载的 loop 设备、两个测试标记及 Protocol=null；拒绝真实根目录或普通物理磁盘。先核对旧测试运行时完整性，拒绝未完成任务，再从新的空出厂目录生成维护文件，仅刷新克隆中的冻结代码与元数据，保持公钥／信任／渠道原字节。它不是可用于现役设备的运行时升级工具，未放宽 install-update-runtime.py 的离线出厂限制。

后续先完成配置中设备的冻结维护组件独立升级、安装与回退方案，并补齐系统软件包维护的录音协调，再安排现役安装与 E8628i 的 TS1／TS2 明文 PTT、可懂语音和开销对比。用户要求的完整版本更新功能最后研究，Stable／Dev 与已发布 v0.1.0 镜像保持原状。


## 真实 systemd 验收夹具

`test-fixtures/recording-maintenance-guest.py` 配合 `recording-maintenance-runner.py`（均位于 scripts/）通过实际的 `dmr-app-update@.service` 调用冻结入口。夹具创建独立测试管理员和一次性测试签名密钥，只能在有明确内核参数、三个测试标记、无网卡和 NullController 的 ARM64 客体中执行。未满足条件时，在加载客体辅助脚本和电源清理之前退出；运行器也要求独立挂载卷、显式环境变量及无网络命名空间。

先用原 prepare-recording-test-image.sh 准备专用克隆，再在无运行 VM、无 maintenance.qcow2 时执行 scripts/test-fixtures/prepare-recording-maintenance-test.sh，设置 DMR_RECORDING_VM_TEST=1。准备容器的 /image 是可写克隆，/project 是只读源码，/fixtures 是经过构建校验的 ARM64 解码目录。不要对现役卡或发布镜像执行此步骤。

运行容器使用 --network none，设置 DMR_RECORDING_MAINTENANCE_TEST=isolated；将同一克隆卷挂载到 /image，原有内核种子只读挂载到 /seed，源码只读挂载到 /project，单独证据目录挂载到 /results。用 python3 执行 /project/scripts/test-fixtures/recording-maintenance-runner.py。运行阶段不需要 privileged，也不使用 SSH 或外部网口。结果写入 maintenance-result.json，串口保存在 maintenance-serial.log；只有 QEMU 正常退出且客体报告 passed=true 才成功。

夹具计划核对真实非 root 录音服务生成的两段 WAV、两条未挂载 NFS 的待传记录、成功更新、候选健康失败自动回退，以及候选激活后杀掉维护主进程的 OnFailure 恢复。每次核对音频／JSON 摘要、待传数量、无线服务 PID／InvocationID／重启次数及暂停标记的清理。测试重签的是摘要已核对的原核心二进制，不将其记作新核心编译结果。这里的 raspi4b 模拟机不代表物理 Pi 5 或 E8628i 的空口验收。

前两次尝试分别发现运行器缺少 watchdog_disarm=0，及合成候选版本字段的引号不符合现有包格式；修正的都是测试夹具。前者未进入应用验收，后者在目录切换之前被包校验拒绝。失败记录单独保留，不计为升级成功。


## 真实单元回收与启动次数限制

真实 systemd 检查发现，inactive 的准备服务可能已从内存回收，直接执行 reset-failed 会报未加载，从而阻止录音服务恢复。当前方案在同一系统总线连接上，对固定白名单单元持有 RefUnit，完成 reset-failed 和 start 后 UnrefUnit 并关闭连接。这样可以清除停止后仍保留的启动次数计数，也不会依赖 Result 是否恰好等于 start-limit-hit。启动失败仍按原事务恢复，不对未知错误盲目重试。

接口依据为 [systemd v257 的 Manager RefUnit／UnrefUnit 实现](https://github.com/systemd/systemd/blob/v257/src/core/dbus-manager.c) 与 [sd-bus 公开 ABI](https://github.com/systemd/systemd/blob/v257/src/systemd/sd-bus.h)。冻结模块清单保持原样；通过 Python 标准库 ctypes 调用现有系统的 libsystemd.so.0，不导入可替换的应用控制模块。正常维护在停止服务前先检查系统总线引用能力；缺少运行依赖时不创建任务、不停服务。早期开机恢复不执行该检查，也不提前拉起 D-Bus 或应用，保留原启动顺序。

已确认的维护锁忙，或状态类型正确且明确有活动写入／排队帧／后台 I/O，CLI 返回 75，提示等待后重试，不回显内部锁路径或消息。ready 未确认、负数计数、错误字段类型和未知服务状态仍是普通失败，不能被当作已确认的忙碌而自动重试。创建任务后的失败及恢复失败会在本地日志保留异常堆栈，网页和 CLI 仍显示通用错误；持久任务保留以便恢复。

本轮 50 项 ARM64 Linux／OpenSSL 维护回归全部通过，无跳过；另有 5 项拒绝非隔离环境的入口检查及准备脚本 shell 语法检查通过。实际内核中的 43 项唯一检查也全部通过，具体字段与精确源码摘要见新报告，不能用模拟 backend 的通过代替。另有更新中心、管理员入口和写互斥的 38 项回归全部通过。


## 验收边界与回退

三种应用事务先使用原有、没有测试覆盖的服务定义。额外启动计数检查随后才临时覆盖身份刷新 oneshot 的执行命令：确认限流时执行记录未更新，停止后 MainPID／ControlPID 都为零，有效命令仍被次数限制拒绝；再由实际冻结 backend 清除限制并启动成功。查询真实 Refs 确认引用在 reset/start 期间存在、结束后释放，最后清除覆盖、测试 target 和许可文件并 daemon-reload。它没有放宽录音组件的 unit 完整性检查，也不向生产白名单加入测试 target。

维护失败保留持久任务时，应先通过现有冻结入口执行 recover，检查录音 ready、原配置摘要、待传条目和无线服务状态。系统总线不可用时先恢复该依赖再重试，勿为了通过更新检查强停仍在写入的归档。测试用 refresh-recording-runtime.py 只允许显式 loop 克隆，不能拿它修补已配置的现役设备。

本次只读提取并核对实际执行的 13 个冻结文件；worker 和客体脚本都与提交源码相同。原始串口与两段合成 WAV／元数据已保存到本地；临时 Docker 测试卷连同失败镜像已清理，种子卷保留，测试私钥未发布。公开报告只有合成场景、布尔检查、格式和摘要。虚拟环境曾出现 Null Modem 内部超时，所以本轮不作真实转发丢帧或 Pi 5 资源开销结论。WAV 由认证 HTTP 实际读取并验证格式，交互式播放按钮与实际听音仍须独立验证。


## 已配置设备迁移的独立进度

[冻结组件迁移说明](runtime-migration.md)记录了签名包与目录事务原语的 45 项 ARM64 用户态测试。随后已加入真实 systemd 生命周期保护及独立恢复验证，详见迁移说明；现已有显式入口并完成现役冻结更新器迁移，但录音组件仍未部署，不替代已有的隔离应用维护／归档队列验收。系统小更新的独立协调进度见[系统录音维护说明](recording-system-maintenance.md)。
