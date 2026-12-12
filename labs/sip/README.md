# SIP Lab 5 · 2026-12-13

供开发者在 Pi 5 上复测。这里有两套分开的测试。**现役 DMR 无线端不能接打电话。** 实线只测试手机拨入，不外呼、不保存通话音频。常驻注册由本机管理员选择安装。默认使用原有网关配置。手动启用本地过滤只改变 Host 的本机端口。[账号管理面板](../../docs/sip-panel.md)随开发渠道应用更新。单独安装应用包不会启动实验组件。

| 路径 | 已验证的范围 |
| --- | --- |
| 手机 → Aussie Broadband → Pi | 一条空闲线路实际注册和注销均收到 SIP 200。手机拨入，自动接听。测试者听到了提示和三个正确的回音。没有转发到电台 |
| 虚拟手台 ↔ Host ↔ Gateway ↔ 本地电话服务 ↔ 虚拟 SIP 手机 | 在断网 ARM64 容器和实际 Pi 5 的私有网络空间运行，使用伪终端和合成音。测试双方拨入、接听、挂断、未接取消、双向语音帧、分机选择、组内提示及接听后单台私呼 |
| 尚待验证 | 实体手台、双工板及真实语音的端到端通话，时隙被占、冲突和信号中断时的行为，真实号码外呼和费用控制。没有发布含此功能的新整卡镜像 |

## 下一阶段目标 · 双时隙一键接听

**守听 TG91（TS1）或 TG46001（TS2）时，听到来电提示后，在当前信道短按一次 PTT 就能接听。** 手台无需切换信道、区域或打开菜单。第一台获准接听的手台接通后，其他手台停止响铃。网关在接听时隙自动转为单台 DMR 私呼。接通提示后，按住 PTT 讲话，松开收听。挂断或超时后，手台继续守听原话组。

首轮验证机型为 Motorola XiR E8268i。原有 TS2 单时隙场景仍要求私呼。[双时隙场景](check_pickup.py)在隔离环境中使用模拟 TG16000095 提示，接受对提示组的组呼应答或对提示源 16000096 的私呼应答，接通后只向应答手台私呼，独立验证 TS1、TS2 的双向语音和挂断后原话组恢复。模拟公共主站用来检查电话流量是否泄漏。实体手台回呼行为尚未验证，实验组号不应用于现役网络。

## 单线路组件

[账号测试](test_profile.py)在隔离网络中依次运行两个临时账号。UDP 场景验证独立认证名、域和非默认端口，TCP 场景验证单连接注册和释放。常驻进程保留原有两行凭据格式，新增账号由本机控制程序生成版本化凭据。仅允许一个账号处于注册状态。

已安装常驻线路的开发机需先用 stage.py 生成新的版本目录。在隔离环境中验证 SHA256SUMS、运行 selftest.sh，核对原始 dmr-sip-line.service 和凭据已存在，保留原目录并原子更新 /opt/dmr-sip-lab/current。使用 dev.12 或更高版本的面板，安装 [dmr-sip-switch.service](dmr-sip-switch.service) 至 /etc/systemd/system 并重新加载服务定义。此单次任务由管理员确认操作触发，无需启用开机自启。更新版本目录不会主动注销当前线路。

## 双时隙验收条件

| 场景 | 验收条件 |
| --- | --- |
| 两个时隙分别守听 | 各用 TS1 和 TS2 完成一次接听。只短按一次，无需再次确认。忙时不打断已有通话，空闲后在来电有效期内重试。取消或过期后不补响。 |
| 两台手台同时应答 | 只接通第一台有效应答的手台，锁定其 ID 和时隙。另一台不能接管或挂断这通电话。 |
| 普通通话与接听并存 | 仅在有效来电窗口识别明确的本地应答。向 TG91、TG46001 正常讲话或无关手台按 PTT 均不得触发接听。 |
| 私呼与长停顿 | 核对首次应答和后续每轮 PTT 的实际呼叫类型、目的 ID 和时隙，覆盖超过手台呼叫保持时间后的再次讲话。不能假设手台会一直回复私呼。 |
| 隔离与恢复 | 两个时隙上都不得向 BrandMeister 转发电话提示、控制或语音。验证电话服务离线、网关重启、通话中断和超时。无法确保隔离时禁止接通或继续桥接。会话结束后清除临时路由，恢复原业务。 |

保持 SIP 常驻注册。外呼仅限预设联系人，禁止任意键盘拨号。先用断网模拟环境验证并记录结果，实机验收须单独记录。未经另行授权，不启用电话无线发射、真实外呼或运营商线路与无线端的桥接。

## 一次注册上的双时隙呼入和预设外呼

在装有此版测试包的 Pi 上从该版本目录运行 `sudo sh labs/sip/selftest.sh dual`。入口以临时非特权用户启动，网络仅有回环接口，隐藏物理串口、真实配置和运营商凭据。使用合成号码、临时联系人文件、模拟手机、虚拟双工板、本机 Host 和 Gateway。不会安装服务或把模拟配置写入现役网关。省略参数时运行原有自测。

| 脚本 | 通过条件 |
| --- | --- |
| [抢接](check_race.py) | 一个时隙回复提示组，另一个时隙私呼提示源。两个时隙都有尚未完成的应答，先收到有效结束帧者接通。先按住但后松开的一方不能获得语音或挂断。两个时隙分别获胜一次 |
| [占线](check_contention.py) | TS2 播放模拟公共通话时，TS1 先响，TS2 空闲后重试。反向场景中 TS1 忙，主叫取消，空闲后不补响。检查虚拟板收到的公共语音帧 |
| [双向连续通话](check_combined.py) | 同一模拟线路完成两次预设外呼和两次接听，确认自动续注册、进程不变、模拟手机实际收到的目标、双向音频、挂断后原话组恢复，以及模拟公共主站未收到电话流量 |
| [预设集成](test_panel_presets.py) | 源码树中运行 `PYTHONPATH=dashboard python3 -B labs/sip/test_panel_presets.py`。让面板控制服务在临时目录保存、清除虚构联系人，核对加载后选出的目标，拒绝空表和重复号码 |

上述 `dual` 测试使用 `--fixture-duplex`，拨号地址固定为本机回环。选择器使用加载时的联系人快照。测试用例还验证了倒序加载、错误呼叫类型、未经允许的来源和越界索引。挂断后 8 秒内忽略新的外呼操作，避免迟到的私呼回复被解释成重拨。此保护不妨碍新来电。

在同一个版本目录运行 `sudo sh labs/sip/selftest.sh private`，验证两条时隙私呼回复提示源的完整通话。该入口和 `dual` 使用相同的隔离设置。两种接听方式都要求允许名单中的手台在本时隙完整提示结束后的 3 秒内开始应答，短按结束并收到有效结束帧才接通。重复的接听帧不会作为语音转给手机。空闲时私呼 16000096 不会外呼，普通话组 PTT 不会接听。该实验不需要增加手台联系人。

### 手台误回原话组时的提示

接听后，若手台在当前通话时隙向原话组或来电提示组发话，桥接程序会丢弃该段语音。检测到松键后，网关向当前接听者发送一次下降双音的私呼，提醒这句话未送达手机。请等提示结束，确认手台回复目标为电话私呼后重说。新的有效私呼、挂断和线路故障会取消等待中的提示。该处理只影响网关的转发，无法撤回手台已经发出的射频信号。

`private` 自检会模拟超过 8 秒的停顿和一次误回组呼。测试逐时隙核对虚拟双工板收到的私呼地址和提示音负载，确认模拟手机和公共主站未收到误发语音，再验证私呼重试、下行语音及挂断后的原话组恢复。

**实体手台仍待验证。** 虚拟串口可以控制应答帧的类型。真实 XiR E8268i 是否在原话组信道上将首次按键发往提示组或提示源、在私呼提示后向正确的私呼 ID 回复，必须分别测量。超过回呼保持时间的普通组呼会被测试网关拦截，不能当作电话语音。若手台回落至原话组，通话者需要知道自己尚未被电话一方听到。现场尚未启用此拦截功能，不能在现役话组试按。

## 面板账号与预设外呼认证

在暂存版本目录运行 `sudo sh labs/sip/selftest.sh profile`。该入口使用私有网络和虚构账号，隐藏现役凭据、串口和网关配置。原来的 `--standby` 服务没有拨号权限。测试不会连接真实运营商，也不检查运营商是否允许外呼或如何计费。

- [UDP 代理](check_profile_bridge.py)模拟注册和拨号两次独立的身份验证。注册服务器与 SIP 域名不同，认证账号与线路用户名不同。模拟手机经代理向两条时隙发起来电，虚拟手台分别应答并回传语音。模拟手机还会核对收到的外呼目标。在预设外呼接通后，模拟对端发起 REFER 转接，客户端须返回 403，原通话仍可传回手台语音。
- [TCP 校验](check_profile_tcp.py)检查同一连接上的预设呼叫、407 认证、越界和未授权选择。模拟服务器返回 302 要求改拨另一个号码，客户端应结束通话并等待下一次授权。
- [面板格式校验](test_panel_presets.py)使用面板的真实编码器核对测试账号的字段顺序。面板拒绝回环地址，因此测试只替换服务器地址，保留域名、端口、协议和认证字段。

隔离桥接程序在指定 `--profile` 时从标准输入读取单份 `profile-v1`。无联系人表时仅能接听。有预设时，独立的 `--profile-duplex` 子进程按账号域名生成目标地址，经过同一账号的服务器、端口和传输协议发送。控制通道只接收预设索引。请勿在公网运行此实验程序或向其传入真实账号。

## 加密凭据与手台名单

在已配置 systemd 主机密钥的 Pi 上，从暂存版本目录运行 `sudo sh labs/sip/selftest.sh credentials`。该自检只加密虚构资料。临时服务使用动态用户、私有网络和虚拟串口，屏蔽真实凭据库和网关设置，不改动现役服务。

[桥接入口](bridge_service.py)的 `--credentials` 模式从 systemd 只读凭据目录加载配置，只把运行状态与续注册次数写到独立的运行目录。该入口依然要求隔离网络。当前系统尚未把运营商账号交给无线桥接。

| 凭据 | 用途 |
| --- | --- |
| `sip-line` | 支持面板生成的 `profile-v1` 和原始两行 Aussie Broadband 凭据。早期格式仅在进程内转换，保留密码中的首尾空格 |
| `sip-route-v1` 与 `bridge.json` | 校验本地路由标记、固定端口、站点和手台名单。标记只反映配置意图，不能单独证明现役网关已完成分流 |
| `sip-policy` | `inbound-v1` 仅接听，忽略已有联系人。只有 `presets-v1` 才加载预设。策略缺失或无效时拒绝启动 |
| `sip-presets-v1.json` | 只在明确允许预设外呼时提供。此时空表、重复号码、越界或缺失均阻止启动 |

站点 ID 可以和一台手台共用。授权仍须显式列出这台手台，两台手台之间必须使用不同 ID。自检用 TS2 验证共用 ID 手台的接听、语音、挂断和预设外呼，并同时测试未获授权手台被拒绝。此验证不改变 BrandMeister 的身份规则。

## 话组录音与电话暂停

实验路由固定使用本机 UDP 端口。MMDVMHost（62034）经桥接程序（62032）连接 DMRGateway（62031）。网关配置不变，普通话组录音仍只监听 62032 与 62031 之间的流量。桥接程序双向拦截本地电话号段，并按方向、时隙和流 ID 拦截延迟到达的尾帧。

面板默认保持原来的直连方式。文件 `sip-route-v1` 由本地端口切换工具管理，内容须为 `local-v1` 加换行。标记损坏或已切换路由的 Host.ini 丢失对应标记时，面板会取消应用。**不要在现役设备手工创建标记。** 实验路由中，桥接程序完全退出会同时中断普通话组和电话，避免电话流量绕过拦截。

隔离实验进程 `bridge_service.py` 收到 `SIGUSR2` 时暂停电话，保留注册和普通话组转发，收到 `SIGUSR1` 时恢复电话。这两个信号仅适用于该实验进程，切勿用来控制现役线路。

在暂存版本目录运行 `sudo sh labs/sip/selftest.sh capture`。自检在独立网络中给回环抓包程序授予 `CAP_NET_RAW`，启动桥接测试子进程前清除其继承和环境能力。自检使用合成数据，核对 TS1 和 TS2 的 RF、NET 四路均能解码、录音入口没有电话帧、抓包无丢包。录音输出只统计字节数，不保存音频。

## 不连接 SIP 的独立过滤器

[过滤器](route_guard.py)可以单独运行。它只读取本地路由标记，不读取账号、预设、手台名单或串口，也不会生成语音帧。成对配置的 Host 和 Gateway 通过回环地址的中间端口通信。进程退出时两端都没有直连后备路径，普通话组也会中断。重启后要等到新的有效语音头才恢复转发。

- 两个方向、两个时隙各自记录已通过校验的语音流。语音头与结束帧的源、目标、呼叫类型必须和外层地址一致。保留源或目标、旧提示目标、改址、孤立语音和错序尾帧均不能开启公共通话。
- 仅转发能核对地址的普通明文语音、双向心跳及从 Gateway 发往 Host 的信标请求。没有目标和时隙的独立别名与定位消息、集群控制、数据业务和不支持的信令均丢弃。缺少语音头的迟入通话可能听不到。此限制也适用于共用该过滤器的实验电话桥。
- 独立进程与实验电话桥使用同一个端口，二者不能并行绑定。状态文件中的 `listening` 代表已绑定，`peers` 代表近期收到两端的心跳。心跳无法证明真实网关的转发规则，也不表示电话已开通。

在暂存目录运行 `sudo sh labs/sip/selftest.sh guard`。自检使用临时路由标记和私有回环网络，先逐字节核对四路并发流量，再通过虚拟串口、实际 Host、Gateway 与模拟主站检查停机、重启和两时隙通话恢复。暂存和自检都不会改写现役配置或启用服务。**现役直连模式下不要发射电话联系人 ID。**

## 现役网关的本地端口切换

从经核对的 ARM64 暂存目录运行 `sudo sh labs/sip/selftest.sh switch`。它在私有网络中先制造一次过滤器启动失败，验证旧 Host 文件和话组恢复，再执行成功切换，检查两侧的心跳、UDP 套接字归属和重复执行。测试全过程用一个 Gateway 进程和一个模拟公共主站。另用 `sudo env PYTHONPATH="$PWD/dashboard" python3 -B labs/sip/check_guard_unit.py` 检查 systemd 的系统权限与端口约束。两个临时服务共享单独的网络命名空间，均无法使用实体串口。

[切换工具](route_switch.py)仅供本机管理员操作。先在上述测试通过的版本上将 `/opt/dmr-sip-lab/guard` 指向由 root 管理的该版本目录，将 [过滤服务](dmr-route-guard.service) 原样安装为 `/etc/systemd/system/dmr-route-guard.service`，权限 0644，重新加载 systemd。不要改动现有 SIP 线路的 `current` 链接。新服务默认停用。运行以下命令只检查配置和运行端口。

```sh
cd /opt/dmr-sip-lab/guard
sudo env PYTHONPATH="$PWD/dashboard" python3 -B labs/sip/route_switch.py
```

只有在接受上述业务限制并安排好 Host 短暂中断之后，才可启用过滤。先用 `sudo systemctl enable dmr-route-guard.service` 建立 Host 启动依赖，再给检查命令追加 `--pair`。该操作检查两个时隙、由面板生成的配置和服务文件，持有与面板相同的维护锁。它只调整 Host 的回环端口和本地路由标记。Gateway 和常驻 SIP 线路无需重启。过滤服务本身没有拨号、接听或生成无线语音的权限。完成后重新执行不带参数的检查命令，确认 `layout` 为 `paired` 且 `paired_peers` 为 `true`，并通过仪表盘核对普通通话。

初次直连试切换失败，且配置仍符合预期时，程序会恢复原文件和 Host。若中途断电，或已切换的过滤器出现故障，排除故障后重新执行 `--pair` 修复。此时不回退到直连。禁止手工删除标记来绕过过滤。未收到双向心跳时不要进行电话测试。

## 双进程语音联调

[线路进程](linked_line.py)负责 SIP 注册与续期。[本地过滤进程](linked_guard.py)处理双时隙接听、呼叫状态和语音，不能读取 SIP 密码或预设电话号码。两者通过本机的 `AF_UNIX / SOCK_SEQPACKET` 连接，核对对端用户、路由、手台名单及策略。连接中断后释放通话，保留正常的本地过滤和线路注册。

在已核验清单的暂存目录中运行以下隔离测试。使用临时账号、虚拟手台和模拟运营商，不使用现役串口或运营商账号。

| 命令 | 检查范围 |
| --- | --- |
| `sudo sh labs/sip/selftest.sh inbound` | 两条时隙分别接听并传递语音，确认未发出外呼 INVITE |
| `sudo sh labs/sip/selftest.sh linked` | 增加预设外呼、拒绝转接和连接故障恢复 |
| `sudo env PYTHONPATH="$PWD/dashboard" python3 -B labs/sip/check_linked_units.py` | 在 Pi 上用不同的 systemd 动态用户运行过滤、线路与模拟设备，检查双时隙接听、续注册及释放 |
| `sudo env PYTHONPATH="$PWD/dashboard" python3 -B labs/sip/check_linked_units.py --presets` | 使用隔离代理和虚构预设，在 TS1、TS2 各接听及拨出一次。检查两端解码音频、私呼目标、未配置预设、维护锁、禁止延迟补拨和两端挂断。 |

实验覆盖配置 `linked-guard.conf`、`linked-line.conf` 依赖先完成本地路由配对，引用 `/opt/dmr-sip-lab/link`，不会随测试自动安装。两端从 `/etc/mmdvm-dmr/sip-policy` 读取相同的单行策略，`inbound-v1` 仅接听，`presets-v1` 允许预设外呼。只有后者的线路进程才加载 `linked-presets.conf`。重启后默认待机，注册成功不代表已开启电话无线端。实体手台首次应答的目标及误回原话组时的隔离仍须单独验证。

### 仅接听的限时隔离试验

在已校验的实验包目录中运行 `sudo env PYTHONPATH="$PWD/dashboard" python3 -B labs/sip/check_linked_units.py --trial`。脚本使用独立网络、临时凭据和虚拟串口，测试持续约两分钟。该命令不会启用真实线路、实际手台或双工板。

- `trial-v1` 是双进程专用策略。过滤进程只允许本机两端之间的心跳，阻断双向公网 DMR 数据帧。即使电话进程未连接、试验结束或重启，也不能从测试策略自动切回公网。普通模式沿用原转发规则，收到提示的时隙会拦截名单内手台在接听窗口误回原话组的语音流。其他时隙的普通业务仍可使用。
- 所有桥接模式都使用新版 `linked-line.conf`，请同步替换旧的 `linked-trial.conf`，避免重复传入文件描述符。持久部署时将 `linked-lock.tmpfiles` 安装为 `/etc/tmpfiles.d/dmr-sip-lock.conf`，确保冷启动时先创建锁文件。由 systemd 以只读方式打开已存在的 root 维护锁 `/run/lock/dmr-updates.lock`。测试期间持有共享锁，配置写入和更新可能提示忙。维护正在进行时拒绝本次开启，维护结束后必须重新申请。缺少有效锁描述符会拒绝启动该测试服务。隔离测试使用单独的锁，不占用现役维护锁。常态模式在接收来电或发出预设拨号之前加锁，收到 SIP 进程确认空闲后释放。维护冲突时终止本次请求，不能延后补拨。常态待机允许配置写入。
- 线路进程不装载号码本。两端核对同一单调时钟截止时间，重复请求不续时。取消、断链和到期会解除电话连接。到期会结束正在进行的模拟通话，线路仍可续注册。模拟测试的临时服务在退出时自行清理，不影响现役注册。
- 用模拟主站检查两个方向的普通语音均被隔离。逐时隙发出一次原话组错误应答，必须没有接听且无公网转发。下一轮提示后分别使用组呼回复、私呼回复，核验接通后的语音、挂断、超时、重复请求与过期后的来电拒绝。
- 面板只读取 `/run` 中两端的短时状态。测试进程最多保留 32 条去标识事件，面板展示最近 8 条相关记录。记录不包含语音、电话号码、账号或手台 ID。提示事件只说明数据已发往 MMDVMHost。实际手台是否听到、是否在当前时隙返回正确目标，以及松键后是否能持续私呼，仍需实机核对。

**测试策略会暂停公网语音。** 到期只结束电话接听窗口。退出测试时要明确恢复普通过滤配置，核对两侧心跳、主站与普通通话，不能把 Host 直接改回公网通路。任何程序都无法撤回手台已经发射的本地无线信号。

## 独立进程验证

在暂存的版本目录运行 `sudo sh labs/sip/selftest.sh service`。该测试需要 Linux 文件保护标志及已编译的 ARM64 实验组件。自检使用隔离网络中的临时目录，隐藏现役账号和串口。它不会安装开机服务。

[独立桥接程序](bridge_service.py)在单独进程内读取本地端口、站点 ID、允许的手台 ID 和可选的预设表。它不加载虚拟手台或模拟主站脚本，不留存测试用语音帧列表。没有预设文件时只允许接听，格式错误的预设会阻止启动。程序只支持隔离网络中的本地测试注册端。

[外部测试](check_service.py)通过模拟手机和虚拟串口观察系统行为。使用两台全新 ID 的手台分别在 TS1 和 TS2 接听，验证手机收到语音、其他手台不能抢接或挂断、模拟公共主站收不到电话帧。再核对预设外呼的实际 SIP 目标、注册续期和进程退出时注销。测试数据均为合成值。允许名单检查的是无线电 ID，无法证明操作人员身份。

| 临时配置 | 用途 |
| --- | --- |
| `bridge.json` 内的 `station` 与 `members` | 站点与一至两台不同的获准手台，拒绝重复、电话保留段及非法 ID |
| `host`、`gateway`、`bridge` | 三个互不重复的本机 UDP 端口，只使用回环地址 |
| `sip-presets-v1.json` | 可选，读取与面板相同格式的快照，测试使用虚构号码 |
| `state`、`renewals` | 本次实验的线路状态及续期计数 |

## 常驻线路和双时隙通话

在重新编译并暂存的隔离版本目录运行 `sudo sh labs/sip/selftest.sh standby`。需配套本版 `subscriber.c`，旧版实验端会绕过来电就绪检查。自检先验证原来的单次回音，随后在新的模拟注册中执行[连续待机测试](check_standby.py)。

[Line](line.py) 统一管理注册状态、续期计数和媒体入口。[通话控制](standby_calls.py)要求本地 Host、Gateway 和 SIP 都在线。就绪确认每次只允许一通模拟电话。模拟主叫立即取消时，即使收到来电和挂断两个事件的间隔很短，也须重新确认就绪。暂停时保留注册，同时拒绝新来电和预设外呼。回音与双时隙通话不能同时占用同一个端点。

测试覆盖关停中的拒绝、同一次轮询内取消来电、通话中主动暂停、网关重启、恢复后接听和续注册。普通话组恢复探测结束后等时隙释放再检查同步提示。占线时只提示空闲的时隙，详见 `dual` 测试。

已安装的常驻服务仍然只支持单次回音。通话控制只允许在非特权、仅回环网络、无真实串口的环境中绑定测试注册端。模拟预设始终发往回环地址，系统不会从真实线路向运营商拨号。

## 本地号码表和故障自检

[手台录入清单](../../docs/sip-number-plan.md)由 [号码表](../../dashboard/dmr_dashboard/sip_plan.py) 生成。01–16 为外呼预设，95 为来电组，96 为私呼回话，97–99 为拒接和挂断指令。双时隙测试在两个方向隔离整个 16000000–16000999，旧提示组仅拦截，不再触发动作。默认单时隙测试仅用于旧流程回归，不能据此判断双时隙路由。

运行 `sudo sh labs/sip/selftest.sh faults`，使用与双时隙实验相同的隔离条件。

- [控制键](check_controls.py)核对来电拒接、结束全部、另一台手台不能强制挂断、保留 SIP 注册、空闲回复和未分配目标不会误拨。
- [链路测试](test_link.py)覆盖两个时隙、两个方向和整段号码，并检查同一语音流中途改变地址时的拦截。
- [故障测试](check_faults.py)和[通话处理](call_engine.py)核对语音中途更换网关、SIP 进程退出、媒体队列清理、旧数据不重播及普通话组恢复。

## 预设联系人与手台外呼测试

手台选择本地私呼联系人，按一次短 PTT，收到完整结束帧后才生成一次拨号动作。[预设表](presets.py) 将私呼 ID 映射为联系人索引。号码仅由测试端预先加载。通话事件和手台发送的数据都不包含电话号码。测试后端只向回环地址发起 SIP 呼叫。**真实运营商的注册进程不加载这张表，也不接受拨号命令。**

* 支持最多 16 个不同的澳洲手机号码，接受以 `04` 开头的十位数字或对应的 `+614` 国际写法，归一化后检查重号。拒绝保留 ID、重复别名、短号码、特殊拨号字符、分机后缀、SIP 地址和任意键盘拨号字符串。
* 两个合成联系人使用 [ACMA 公布的虚构手机号](https://www.acma.gov.au/phone-numbers-use-tv-shows-films-and-creative-works)。测试倒序加载联系人，再按手台 ID 选择。接收端独立解析 INVITE 的 Request-URI，核对目标号码。接听后检查虚拟板收到的呼叫来源、目标和语音载荷，再由对应手台挂断。
* 两个时隙都预留测试 ID 段。组呼误用、未允许的发起者，或在单时隙场景中选择错误时隙均不应触发电话，也不能把保留流量送往模拟公共主站。正常业务组呼单独验证。只有测试网关使用这些规则。
* ID 允许列表只能过滤数据，不能证明操作人员身份。实体手台必须另行确认写频、许可和本地接入控制。实验没有测试真实手机外呼，不能据此判断运营商的实际计费、路由或号码显示。

## TS2 组呼占用与直呼提醒

[可选的时隙冲突测试](check_slot.py)在断网 ARM64 容器中由第一个模拟主站发送 TS2 组呼。第二个模拟主站负责电话提示。分别核对发送队列和虚拟板收到的目的 ID、音频载荷。只在具备下述原生依赖的源码测试环境运行，使用与 `duplex.py` 相同的隔离条件，不进入常驻服务或默认自检。

* 短组呼结束后立即来电，网关仍保留原网络的时隙。每 4 秒重试提示，实测 13.21 秒后虚拟板才收到提示音。时间取决于网关超时与来电时刻，不能用 SIP 振铃判断手台已收到提示。
* 组呼连续占用 28 秒，直呼等待 25 秒后结束。释放时隙后继续观察 12 秒，未收到迟到的提示音。两种场景均未接通电话，没有向第一个主站上传电话数据。
* 实验独占的私呼号码仅在测试网关内有效。现役网关如果两个时隙都设置了 `PassAllPC`，又没有本地分流或拦截，手台私呼可能被转发给公共主站。请勿在这种配置下用实体手台测试电话联系人。

## 常驻注册与手机回听

运营商接听端与模拟手台测试现在共用 [音频接口](pcm.h) 和 [SIP 接听进程](subscriber.c)。真实线路没有接入无线设备。启用常驻服务后，Pi 随系统启动注册，按服务器有效期续租。空闲时返回 SIP 480，不自动接听。测试者从本机开启一次回听，结束后仍使用原有注册。运营商对未接电话的转移或语音信箱策略仍可能生效。

| 操作 | 预期行为 |
| --- | --- |
| `--status` | 本机查看待机、等待来电或通话中状态，不触发注册 |
| `--echo-once` | 常驻服务运行时复用它，终端显示一次性四位码。等待约 260 秒，限一次来电 |
| `--cancel-echo` | 取消本轮回听，保持待机 |
| `--register-once`、`--receive-test` | 仅供没有运行常驻服务的空闲线路。常驻服务运行时拒绝重复注册 |

**回听步骤**　用手机拨入，听到两声后输入当次四位码。听到高音后说一句三秒内的短句，等短音结束后听回放。错误码直接结束，当次不进入采集。三秒语音经过 150 个 20 ms 编码帧和 50 个 DMR 突发，再解码并由 SIP 回传，不写入录音库。测试者已确认实线回听清楚。单次实线回听发生在启用常驻注册之前。常驻切换、续租及连续来电复用由隔离测试覆盖。

```sh
cd /opt/dmr-sip-lab/current
sudo python3 -I -B labs/sip/receive.py --status
sudo python3 -I -B labs/sip/receive.py --echo-once
```

**首次部署**　只在本机使用已验证的独立测试包。将完整目录以 root 所有、其他用户不可写的方式安装至 `/opt/dmr-sip-lab/current`。可以使用指向同级受信任版本的软链接。核对 `SHA256SUMS` 和来源后运行离线自检。以下命令仅用于新装，已有密钥文件或已装服务时停止。不要把运营商凭据带入镜像。用 [systemd-creds](https://www.freedesktop.org/software/systemd/man/latest/systemd-creds.html) 和本机密钥保护凭据，仍需保护设备和主机密钥。

```sh
set -eu
cd /opt/dmr-sip-lab/current
sudo sh labs/sip/selftest.sh
sudo python3 -I -B - <<'PY'
import getpass, os, pathlib, subprocess
os.umask(0o077)
dest = pathlib.Path('/etc/credstore.encrypted/dmr-sip-line')
dest.parent.mkdir(mode=0o700, exist_ok=True)
if os.path.lexists(dest) or os.path.lexists('/etc/systemd/system/dmr-sip-line.service'):
    raise SystemExit('Existing SIP line. No changes made.')
user = getpass.getpass('SIP username ').strip()
password = getpass.getpass('SIP password ')
if not (user.isascii() and user.isdigit() and len(user)<63 and
        password.isascii() and password.isprintable() and 0<len(password)<255):
    raise SystemExit('Invalid account format')
subprocess.run(['systemd-creds','encrypt','--with-key=host','--name=sip-line','-',str(dest)],
               input=(user+'\n'+password+'\n').encode(), check=True)
PY
sudo install -m 0644 labs/sip/dmr-sip-line.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now dmr-sip-line
```

使用 `systemctl is-active dmr-sip-line` 检查进程，还需用 `--status` 核对线路注册状态。仅需停用时执行 `sudo systemctl disable --now dmr-sip-line`。正常停止会请求注销。应用包和固件不会自动部署这条线路。

## 独立分机提示测试

接通后听两声提示。每次输入两位，等回音播完再试下一项，无需按井号。单独运行的分机测试只反馈提示音，接听后最多 45 秒，每次启动最多六通，约 15 分钟自动注销。测试期间这个账号的其他来电也可能被接听，仅用于获准测试的空闲线路。通话按运营商资费计费。

| 手机按键 | 电话端反馈 | 隔离模拟的目标 |
| --- | --- | --- |
| 21 | 一声高音 | 第一台手台 |
| 22 | 两声高音 | 第二台手台 |
| 20 | 三声高音 | 本地组只播放提示，第一台完整有效应答后转为对它的私呼 |

[运营商 BYO 配置](https://www.aussiebroadband.com.au/help-centre/phone/byo-voip-settings/)中电话显示号码与认证用户名用途不同。实测路径为 SIP UDP 5060、Digest、G.711 和 [PJSIP 按键事件](https://docs.pjsip.org/en/latest/specific-guides/sip/dtmf.html)。仅允许注册代理对应的来源地址及端口呼入。使用多个信令入口的运营商可能不适用。测试构建没有 TLS 或 SRTP。来源地址检查不能证明主叫身份。

## 手机与手台的边界

* 手机侧可按分机。无线端实验只接受预置私呼 ID，短按 PTT 并收到合法结束帧后才触发动作。无线输入不能拼接电话号码。网关无法区分从通讯录选择 ID 和手输同一 ID，严格禁止手拨还需在手台侧限制。
* 双工板上行命令 `0x18` 和 `0x1a` 分别对应 TS1、TS2。DMRD 的第 16 字节最高位表示时隙。[Host 源码](https://github.com/g4klx/MMDVM-Host/blob/e7757d2bc825287318c8ca51f6039ba92f21fc08/DMRNetwork.cpp)与[解析器](../../dashboard/dmr_dashboard/recording_dmr.py)可交叉核对。监听中的手台不会自动上报所在时隙。
* 旧版模拟场景固定 TS2。普通组呼信道收到提示后不会可靠地改成电话私呼。应为实际试验准备独立信道、预置私呼联系人和接收组。不要在公共话组按 PTT 测试。实验 ID 都是合成值，不能据此配置线上网络。
* 隔离的第二个 DMR 网络优先匹配两个时隙上的保留私呼和提示组。测试电话服务离线时，模拟公共主站收到的保留帧为零，TS1 普通组呼仍能到达。默认直连配置仍使用原业务规则。**不能直接在现役手台拨实验 ID**。
* 下行使用本地产生的提示。接听前丢弃手机语音，接听后只发给抢答成功者。单台私呼仍可能被其他接收设备收听。无线端按 PTT 时暂停下行，策略超时为 180 秒。当前 subscriber 原生测试端会在 60 秒结束单次通话，两者以先到者为准。
* 联网业余电台需要防止未获许可者操作，见 [ACMA 操作要求](https://www.acma.gov.au/amateur-radio-operating-procedures)。组外来电不能仅凭主叫显示、分机号或 DMR ID 获得发射权限。实际互联前需确认当地许可、操作控制和运营商条款，另行验证独立身份认证、占线保护、限额及故障时的隔离。家用环境本身不能证明具备这些条件。

## 复现

普通策略测试用 Python 3 在项目根目录执行。

```sh
PYTHONPATH=dashboard python3 -B labs/sip/test_policy.py
```

ARM64 构建需 Debian 13、GCC/G++、Make、Python 3 和标准构建工具。预先下载两个固定源码归档，并准备 [锁定的 Host](../../upstream.lock.json) 源码。构建脚本在断网、非 root 的新容器中检查归档摘要。使用具备 ARM64 支持的 Docker。以下命令在项目根目录运行，使用一个新的工作目录。容器镜像可用项目的 [Dockerfile.build](../../containers/Dockerfile.build) 构建。

```sh
set -eu
tmp=$(mktemp -d)
mkdir "$tmp/host" "$tmp/lab"
curl -fLsS https://codeload.github.com/pjsip/pjproject/tar.gz/bd4a7189d83d94237b6f42f3b8274664dbe6ff94 -o "$tmp/lab/pj.tar.gz"
curl -fLsS https://codeload.github.com/hicaoc/softdmr/tar.gz/895041b0f6270dfa941fdaf767b0b2357fe2fedc -o "$tmp/lab/codec.tar.gz"
curl -fLsS https://codeload.github.com/g4klx/MMDVM-Host/tar.gz/e7757d2bc825287318c8ca51f6039ba92f21fc08 -o "$tmp/host.tar.gz"
tar xf "$tmp/host.tar.gz" -C "$tmp/host" --strip-components=1
git -C "$tmp/host" apply "$PWD/patches/host-dmr-only.patch"
docker run --rm --network none --platform linux/arm64 --user "$(id -u):$(id -g)" \
  --cap-drop ALL --security-opt no-new-privileges \
  -v "$PWD:/project:ro" -v "$tmp/host:/host:ro" -v "$tmp/lab:/lab" \
  mmdvm-dmr-builder:dev sh /project/labs/sip/build.sh
```

`$tmp/lab/check` 是独立测试包。镜像构建时将新生成的 `$tmp/lab/native` 放到空的 `build/sip-arm64`，只在开发镜像构建容器中设置 `DMR_INCLUDE_SIP_LAB=1`。 [prepare-image.sh](../../scripts/prepare-image.sh) 调用固定白名单 [stage.py](stage.py)，输出至 `/opt/dmr-sip-lab/current`。默认不装。选择包含实验组件时，同时安装未启用的线路服务和账号切换任务。首次开机时在设备上生成本机凭据密钥。登录面板后先保存账号，再显式启用才会注册。未启用电话桥接或外呼，不改动原系统账号、无线配置或更新渠道。发布二进制前需整理各依赖的许可、对应源码和构建说明。此预览仅发布项目源码。

安装到独立目录后由管理员手动运行。使用可信、由 root 管理的安装目录，先执行离线自检。自检需要已安装的 MMDVM-Host 和 DMRGateway。systemd 提供私有网络、私有设备、只读空配置目录和动态用户。它不会打开物理串口。

```sh
cd /opt/dmr-sip-lab/current
sudo sh labs/sip/selftest.sh
```

如需操作真实线路，下面两个入口分开使用，账号只在本机交互输入。第一条会短暂注册并注销，第二条会短时接听。勿在已有设备正在接听的线路上试验。提前结束时对 `dmr-sip-incoming-check.service` 发送 SIGTERM，并核对注销状态。

```sh
sudo python3 -I -B labs/sip/receive.py --register-once
sudo python3 -I -B labs/sip/receive.py --receive-test
```

## 开发核对点

[信令与媒体测试](duplex.py)使用两个 PJSIP 端点及模拟注册服务器。[信道编码](air.cpp)重新排列九个语音参数，生成 Golay 码和白化序列，再交织输出。原有录音解码器承担反向转换。每 20 ms 处理 160 个 8 kHz 单声道样本，每三个编码帧组成一个 DMR 语音突发。测试检查虚拟板收到的地址和语音载荷。合成音验证不能代替真实语音试听。

[接听程序](subscriber.c)支持分机提示、双向音频和待机。[模拟呼叫策略](bridge.py)与[实验网关](radio.py)只用于隔离测试。没有将电话入口接入现役 DMR 服务。构建使用 [PJPROJECT](https://github.com/pjsip/pjproject/tree/bd4a7189d83d94237b6f42f3b8274664dbe6ff94)、[OpenDMR 编码器](https://github.com/hicaoc/softdmr/tree/895041b0f6270dfa941fdaf767b0b2357fe2fedc)、项目已固定的 MMDVM-Host 和 [AMBE 解码器](../../native/recording/README.md)。
