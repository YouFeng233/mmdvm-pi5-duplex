# Pi 5 录音开销、转发对照与现场结果

2026-12-12，Pi 5 ARM64，内核 6.18.65+rpt-rpi-2712，DMR Desk 0.1.2-dev.8。

**TS2 上行及录音通过现场验收。TS1 按用户意见暂按正常使用。** TS1 频道繁忙，本次免做手台发射测试。两时隙的实际网络下行均有[管理员浏览器回放记录](recording-contacts-pi-live.md)。用户确认网络录音清晰。

## 现役热点的现场证据

操作者报告 TS2 上行和录音正常。用户提供的机型是 XiR E8268i。早期验收计划中的 E8628i 与此拼写不同，现场日志无法确认这两次测试实际使用的手台型号。只读核对 Host 日志、录音索引和本机音频接口，找到两次独立的 TS2 RF 组呼。两段都有源、目标、时隙和方向，均以 PTT 松开结束。WAV 均为 8 kHz、16 位、单声道 PCM，长度和 SHA-256 与索引一致，音频非全零。核验在 Pi 上完成，仓库不收录音频、呼号、通话 ID 或现场配置。

| TS2 组呼 | Host BER | 录音包数 | 录音序号缺口 | 擦除帧 | WAV 长度 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2.52 秒 | 0.3% | 42 | 0 | 0 | 40,364 B |
| 1.80 秒 | 0.6% | 30 | 0 | 0 | 28,844 B |

相邻的私呼不在组呼授权内，未见对应录音。现场保持 TS1、TS2 的 RF、NET 四条全组呼授权，NFS 关闭。测试期间没有改动现役服务、录音配置、板卡或启动参数。

### 现场告警的范围

录音开启时，覆盖实测时段的 15 分钟内，Host 在 TS1 报出 54 条含网络丢包率的摘要，其中 25 条大于零，含一次看门狗结束。TS2 的 38 条摘要中有 7 条大于零。这里统计的是报告条数，不能据此换算总丢包率。

TS1 另有 24 条 RF 队列溢出告警，集中在同一次网络通话结束日志之前。TS2 同期没有该告警。Host 在结束阶段会连续入队结束帧，溢出日志没有标记帧类型，无法由这 24 条告警确定损失了多少语音。现役未切换录音开关，缺少同期关闭录音的现场对照，无法确定告警和录音之间的因果关系。录音旁路计数、Host 网络丢包、发送队列溢出应分别观察。

## 同一台 Pi 的隔离对照

另起一套带独立回环网络、虚拟串口和临时 ext4 目录的进程，Host 和 Gateway 的 SHA-256 分别与现役运行程序一致。使用测试配置、本机模拟主站、真实采集过滤器、录音 Runtime、解码库和本地文件写入。现役热点保持运行。测试进程看不到物理串口和现役 MMDVM 配置，不连接外部网络。

每轮两个时隙同时工作，一路从虚拟串口上行，一路从模拟主站下行。每路 180 个 60 ms 语音突发，音频 10.8 秒，含结束等待的测量窗口约 12.36 秒。同一时隙组合使用完全相同的合成输入。先关后开，再互换方向、先开后关。每个语音突发含三个 AMBE 帧。

| 上行 / 下行 | 录音 | 上行匹配 | 下行匹配 | 录音单核 CPU | 录音 PSS 采样峰值 | 录音写入 | 整机均温 | 平均风扇转速 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| TS2 / TS1 | 关 | 180/180 | 180/180 | 0.018% | 17,920 KiB | 0 | 43.48 °C | 10,564 RPM |
| TS2 / TS1 | 开 | 180/180 | 180/180 | 2.943% | 18,342 KiB | 480 KiB | 43.41 °C | 10,568 RPM |
| TS1 / TS2 | 开 | 180/180 | 180/180 | 2.958% | 18,358 KiB | 480 KiB | 43.83 °C | 10,562 RPM |
| TS1 / TS2 | 关 | 180/180 | 180/180 | 0.015% | 17,904 KiB | 0 | 43.41 °C | 10,553 RPM |

录音进程平均占用从单核的约 0.02% 升至 2.95%，增加约 **2.93 个百分点**。两组 PSS 采样峰值的平均差为 **438 KiB**。每个开启轮次另外写入 480 KiB，包含文件和索引开销。温度与风扇反映全机短时状态，不能据此推断长期散热变化。

上行在模拟主站核对语音载荷，下行在虚拟串口核对，按顺序逐个比较 216 位语音数据，排除信令和填充。**关、开分别有 720/720 个语音突发按序匹配**。四轮均未出现 Host 队列溢出。每轮开启时旁路收到 364 个包（含两路的呼叫头和结束帧），内核和应用队列丢包均为 0，两段录音均为 10.8 秒且方向、时隙正确。

本对照覆盖实际 Pi 上的软件转发和本地写入。虚拟串口的处理能力、测试配置和网络时序与现场有差异，无法据此证明真实空口零丢帧，也没有在繁忙的 TS1 上做实发。测试结束时，现役七项服务仍在运行，录音就绪，未见录音告警。

## 复现与核对

[隔离测试脚本](../../scripts/test-recording-forwarding-load.py)和[脱敏结果](recording-fixtures/recording-pi-paired.json)记录了程序摘要、运行顺序与样本。每个三元素数组按 Host、Gateway、录音进程排列。CPU 单位为单核百分比，录音进程用进程 CPU 时钟，两个原生进程用 procfs 时钟滴答。内存取 smaps_rollup，写入为进程 write_bytes 增量，不等于 TF 卡物理写放大。早期[停用基线](recording-component-pi-live.md)和[现场短时采样](real-recording-rpc-pi.md)保留各自负载范围。

复现环境为装有对应应用及解码组件、GCC、风扇和温度传感器的 Pi 5。用 [生成器](../../scripts/generate-recording-test-audio.py) 在独立构建目录生成 synthetic-voice.ambe。将两个 Python 测试脚本、PTY 源文件和向量按下列层级放在隔离测试机的只读目录。脚本校验向量摘要，拒绝以 root 身份、在有外部接口或可见实体串口的环境中运行。

    /opt/dmr-test/scripts/test-recording-forwarding-load.py
    /opt/dmr-test/scripts/test-rf-forwarding.py
    /opt/dmr-test/scripts/test-fixtures/pty-modem-lines.c
    /opt/dmr-test/scripts/test-fixtures/synthetic-voice.ambe

在测试机以临时单元启动。现场复核用相同的隔离参数，经标准输入把这四个文件送至单元私有临时目录，退出后自动清理。

```sh
sudo systemd-run --pipe --quiet --wait --collect \
  -p DynamicUser=yes -p PrivateNetwork=yes -p PrivateDevices=yes -p PrivateTmp=yes \
  -p NoNewPrivileges=yes -p ProtectSystem=strict -p ProtectHome=yes \
  -p CapabilityBoundingSet=CAP_NET_RAW -p AmbientCapabilities=CAP_NET_RAW \
  -p 'RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_PACKET AF_NETLINK' \
  -p TemporaryFileSystem=/etc/mmdvm-dmr:ro \
  -p 'InaccessiblePaths=-/var/lib/dmr-recordings -/run/dmr-recording -/etc/dmr-dashboard -/run/dmr-dashboard' \
  -p RuntimeMaxSec=145 -p TasksMax=40 -p CPUQuota=80% -p Nice=10 -p UMask=0077 \
  -- /usr/bin/python3 -IB /opt/dmr-test/scripts/test-recording-forwarding-load.py
```

[配置、启停和回退](../recording-operations.md) · [验收核对表](goal-acceptance-status.md)
