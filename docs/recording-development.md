# 本地录音开发进度

当前是尚未发布的录音开发代码。离线解码、PTT 分段、持久 WAV/JSON、索引和管理员网页回放已在隔离环境联通；生产后台采集服务、配置入口、容量清理及 NFS 尚未完成。没有在现役 Pi 启用抓包或录音，默认没有授权信道。

## 数据链路与明文边界

固定 ISC mbelib AMBE+2 2450 解码器子集结合既有 MIT FEC，每个 72-bit 空口语音帧产生 160 个 8 kHz、单声道、16-bit PCM 样本。每个 PTT 使用独立预测状态；Python 串行调用上游进程级随机数发生器。检测到不可纠正的 C0 错误输出静音。

33-byte DMR burst 拆出三个语音帧，跳过中间 48-bit 信令。只接收 lo 上固定 Host/Gateway 端口对的 IPv4 DMRD 报文；内核 BPF 检查地址、端口、长度、魔数和 PACKET_OUTGOING，去掉 loopback 接收副本。不代理、发送、修改原流，也不开 UART。

PTT 按时隙、方向、stream ID、源/目标及组呼/私呼区分，最多四路，不混音。授权必须精确指定时隙、目标、组呼/私呼和 RF/NET，空列表不录音。缺少有效完整 LC 呼叫头不做 late-entry 猜测；BPTC、RS、标准 FID/FLCO/options 和 ID 一致才接受明文头。非标准厂商、加密/保护头、PI 头或含隐私/损坏 EMB 的段落不交付。不尝试解密。信令目前严格拒绝损坏，不做信令纠错，弱信号可能跳过整次 PTT。

## 持久 WAV、JSON 与索引

RecordingStore 只采用专属、私有、受控父目录下的目录；非空且无项目标记的目录不会被接管。每次 PTT 的 WAV 与 JSON 先写私有暂存区，完成后 fsync、以目录整体改名，再提交 SQLite WAL 索引。元数据包含时间、时长、TS1/TS2、RF/NET、源/目标、组呼/私呼以及丢包/纠错计数；回放只列已完成项。

崩溃发生在完成文件对与索引提交之间时，从项目标记、元数据和 WAV 摘要恢复索引。尚未完成的 PTT 仅私有保留，不自动转成可回放/归档录音。这样即使磁盘错误阻止了隐私中止标记的写入，旧 PCM 也不会在恢复时被误发布。

写入期间持有共享 /run/lock/dmr-recording-writes.lock；电源守卫使用同一文件的独占锁。power_ready 还要求经对端身份校验的实时 Unix 状态明确证明无活动写入、无待处理帧和后台 I/O；缺失、离线或未知不视为空闲。真实采集服务和 NFS 队列集成仍待完成，尚不能宣称归档队列重启验收。

## 管理员网页回放

/recordings 沿用现有管理员登录。未认证用户不能读取列表、状态或音频。支持时间、时隙、目标 ID/TG 筛选和游标分页，显示本地空间与归档状态。音频通过只读本机 Unix RPC 传递文件描述符，网页不接收文件路径。

WAV 支持单段 HTTP Range、HEAD 与拖动定位。最多两个流，按 64 KiB 块读取，不把整段音频或文件系统路径通过控制 JSON 发送。RPC 校验 SO_PEERCRED，限制请求大小、线程和只读操作；没有删除、执行命令或转发入口。录音组件离线时管理页和电台状态仍正常。

保留深灰表头、灰色表格、粗体和局部状态的设计；播放器只在选择录音后显示。中英文以及 800×480 下的页面宽度经过真实浏览器检查。八百像素的管理页可滚动，主 Caller 屏幕模式的布局不变。

## 已完成的隔离验证

- 原生 C：固定 Host 独立交织表和 mbelib 独立 FEC 路径，对比 120 组参数与 PCM，另测 ABI 边界及四个 C0 错误静音。
- 固定 Host 编码器生成 8 组完整 LC、128 组 EMB，检查全部 EMB 单比特损坏和 LC 受保护位损坏。夹具只包含合成 ID。
- 42 项录音 Python 测试通过：实际 UDP → tap → 两时隙分段 → 原生解码 → 真实持久层 WAV/JSON → 索引；实际 Unix FD 与 HTTP 认证、筛选、Range；进程退出、提交/改名/磁盘失败和电源共享锁。
- 2 项语言构建、16 项既有 HTTP、26 项既有电源回归通过。
- 10 项真实静音无头 Edge 检查通过：匿名隔离、50→52 条分页、时隙/TG 筛选、2.4 秒音频实际播放、拖动定位、中英文、桌面/800×480 页面宽度，以及电源动态错误翻译。
- 隔离原生 Linux 另测 2000 个合成包时 tap 队列溢出，原 UDP 收齐。ARM64 用户态 QEMU 不支持 PACKET_STATISTICS，明确返回未知，不能称 ARM 内核零丢包。

样本为合成 voiced 参数，能形成非静音 WAV，不代表人声可懂度、真实手台或 Pi 5 空口验收。浏览器截图明确带 SYNTHETIC 标识；磁盘数字也为合成值。所有现役设备报告单独保留，不在这些公开证据中。

语言构建同时修复了既有内联词条被重新生成脚本丢弃的问题：保留全部 532 个原有效词条，并补录音文本；后续检测到未合并的内联词条将拒绝覆盖。电源页动态翻译沿用正确的 DMRi18n 名称。

## 构建和复现

Linux 离线编译：

    python3 scripts/build-recording-decoder.py --output /tmp/dmr-audio-build

该命令只编译，不安装、不抓包、不启用信道。逐文件验证 vendored 源码摘要，无在线下载；通用 ARM64 目标实测通过。来源和许可见 native/recording/README.md。

完整原生/抓包测试应在无外部网络的容器或隔离 VM，不能在现役热点运行合成发包。设置 PYTHONPATH=dashboard:tests、DMR_CAPTURE_TEST=isolated、DMR_AUDIO_LIBRARY=构建库路径、DMR_AUDIO_VECTORS=原生 recording-decoder-test.c 产生的 120 帧合成文件：

    python3 -B -m unittest discover -s tests -p 'test_recording*.py' -v

测试编码器及参考来源摘要在 scripts/test-fixtures/recording-*.c/cpp 和 recording-signals.json。浏览器夹具只用于本地合成数据：

    DMR_RECORDING_UI_FIXTURE=1 python3 scripts/test-fixtures/recording-web-fixture.py --wav /tmp/dmr-audio-build/synthetic-voice.wav --port 18791
    python3 scripts/test-recording-browser.py --edge /path/to/edge --output /tmp/recording-browser --url http://127.0.0.1:18791

若用容器，仅把宿主机 127.0.0.1 端口映射到夹具端口。夹具固定合成账号和语音，没有 modem、BrandMeister、MQTT 或系统操作。生产不会安装夹具。

## 尚未完成

接下来连接独立低权限后台采集进程、Web 显式授权配置和实际安装/启停，再做可配置容量/保留期、低空间暂停、NFS 挂载核对/断线补传及真实队列重启持久性。生产录音尚没有可启用的完整配置流程，本提交不作为可用录音版本发布。

需用明确授权信道在手台 TS1/TS2 各做真实 PTT 与回放，测启用前后 CPU、内存、磁盘、温度、风扇和转发丢帧。版本更新功能按用户要求最后研究，包含 Stable/Dev、在线/本地包、平台识别、配置保留/恢复及小版本系统更新。

回退本阶段源代码不需重启核心或改写 MCU；现机没有安装这些新组件。实际采集服务集成后，再补生产配置、启停和回退命令。
