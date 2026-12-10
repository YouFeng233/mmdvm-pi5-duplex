# 本地录音开发进度

当前代码是尚未发布的离线基础组件，未安装为录音服务，也尚未提供网页录音、回放、容量清理或 NFS 归档。默认没有授权信道，不自动录制 TG91 或其他通话。

## 已实现的基础链路

- 固定上游提交的 ISC mbelib AMBE+2 2450 解码器子集，结合已有 MIT AMBE FEC。保留原始版权、许可和上游说明，不包含隐私算法或解密操作。
- 原生共享库 ABI 每个 72-bit 空口语音帧产生 160 个 8 kHz、单声道、16-bit PCM 样本。每个 PTT 使用独立预测状态；检测到不可纠正的 C0 错误时输出静音。
- 33-byte DMR burst 拆出三个语音帧，跳过中间 48-bit 信令。Python 调用串行化，避免上游进程级噪声随机数发生器并发调用。
- 只接收 lo 上固定 Host/Gateway 端口对的 IPv4 DMRD 报文。内核 BPF 同时检查地址、端口、长度、DMRD 魔数及 PACKET_OUTGOING，去掉 loopback 接收副本；不代理、发送或修改原转发流。
- PTT 按时隙、方向、stream ID、源/目标及组呼/私呼区分，四路上限，不混音。处理重复、乱序、序号回绕、有限丢包补静音、结束帧和超时。
- 授权条目必须精确指定时隙、目标 ID、组呼/私呼和 RF/NET 方向。空授权列表不录音。
- 要求有效完整明文 LC 呼叫头，BPTC 行列校验、RS 校验和 ID 一致。非标准厂商、未知 FLCO、加密/受保护头、PI 头或含隐私/损坏 EMB 的段落不交付；缺头的 late-entry 不假设为明文。信令校验目前选择拒绝损坏信令，不做信令纠错，因此弱信号可能跳过整次 PTT。

## 已完成的隔离验证

固定 MMDVM-Host e7757d2 的原始编码器生成 8 组完整 LC 和 128 组 EMB 测试夹具，只有合成 ID。测试检查所有 EMB 单比特损坏和完整 LC 受保护位损坏。

原生 C 测试使用 Host 独立交织表与 mbelib 独立 FEC 路径，对比 120 组参数和 PCM，另验证 ABI 边界、四个 C0 错误转静音。ARM64 编译及离线 WAV 生成通过。

21 项 Python 测试覆盖解码、信令、分段、旁路及完整 UDP → PTT → WAV 链路；两个时隙各输出一段 2.4 秒、8 kHz 单声道 WAV 和独立 JSON。样本为合成 voiced 参数，能形成非静音音频，尚不代表人类语音可懂度或手台空口验收。

隔离原生 Linux 另外验证了旁路队列溢出：录音 socket 自己丢包时，原 UDP 接收方仍收齐 2000 个合成包。ARM64 用户态 QEMU 不支持 PACKET_STATISTICS，此时计数明确显示未知，不能宣称 ARM 内核零丢包。

## 构建与测试

在 Linux 中运行：

    python3 scripts/build-recording-decoder.py --output /tmp/dmr-audio-build

该命令只编译，不安装、不启动捕获、不启用信道。构建前逐文件验证 vendored 源码摘要；不依赖在线下载。默认编译通用目标，未使用本机 CPU 专用指令选项。当前实测架构为 ARM64。

基础解析测试：

    PYTHONPATH=dashboard python3 -B -m unittest discover -s tests -p test_recording_dmr.py -v

完整原生/采集测试应在无外部网络的容器或隔离虚拟机执行，不能在现役热点直接运行合成发包测试。需要 CAP_NET_RAW，并明确设置 DMR_CAPTURE_TEST=isolated。DMR_AUDIO_LIBRARY 指向构建库，DMR_AUDIO_VECTORS 指向原生 C 测试产生的 120 帧合成文件。测试程序和独立编码器源码在 scripts/test-fixtures/recording-*.c/cpp，向量来源摘要在 recording-signals.json。

## 待完成与验收边界

接下来是本地持久 WAV/JSON、索引、后台采集进程和网页回放，再做容量/过期清理及 NFS 持久队列。真实写入须接入电源守卫共享锁，不能用占位状态冒充队列验收。

现阶段没有生产录音启停配置，也没有任何现役转发/丢帧改善结论。需要使用明确授权信道，分别用手台在 TS1/TS2 做真实 PTT 与回放，测录音前后 CPU、内存、磁盘、温度、风扇和转发丢帧。原生 Linux 容器结果不代替 Pi 5 空口结果。

这些组件未被任何生产服务导入，回退本阶段代码不需重启核心或改写 MCU。后续提供实际服务后再补完整启停及回退步骤。

版本更新功能按用户要求最后研究；Stable/Dev、在线/本地包、平台识别、配置保留、恢复和小版本系统更新的端到端验收仍在完整目标中。
