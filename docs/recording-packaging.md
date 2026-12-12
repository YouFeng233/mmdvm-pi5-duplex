# 录音解码器与组件的离线打包

> 以下按阶段保留早期打包与 dev.6 现场记录。后续已在现役设备安装独立更新器与录音组件。当前版本与验收边界见[开发交接](CODEX_HANDOFF.md)。

当前已完成离线应用目录准备、源码与许可携带和测试密钥签名验证；还没有发布可直接热更新的录音版本。录音维护协调源码与文件事务检查已加入，见 [维护记录](recording-maintenance.md)；真实 systemd 安装／升级失败回退及实机手台验收继续单独完成。不会改写已发布 v0.1.0 镜像。

## 已验证的内容

[ARM64 打包报告](validation/recording-fixtures/recording-package-arm64.json) 的 10 项集成检查通过；121 项 ARM64 录音与打包回归测试通过，无跳过。真实 ARM64 编译并加载 ABI 1 解码库，完整项目应用目录包含 357 个文件，测试签名包的清单覆盖 358 个文件；没有使用正式密钥或发布版本。

解码库生成前逐文件核对固定 mbelib 与 AMBE FEC 来源；构建记录绑定 21 个源码／构建脚本／许可文件的完整摘要、ELF 架构、库摘要和实际 ABI 探测。重新编译过程中再次核对输入没有变化。架构由 ELF64 little-endian 头识别，不用构建主机名字代替输出架构。当前应用准备器只接受已验证的 AArch64 ABI 1 库；旧的、不完整的 build-result.json 必须重新构建。

随包包含原始 GPL-2.0-or-later、ISC 和 MIT 文本／作者信息与完整解码器对应源码。构建使用文件前缀映射，实际从随包 source/ 目录离线重建出的共享库与原库逐字节相同。包内库也实际解码了 120 帧合成参数，得到与参考完全一致的 2.4 秒 PCM WAV；这不等于 E8628i 的可懂人声验收。

应用目录同时携带当前独立组件安装脚本、两个固定 systemd unit 和 tmpfiles 定义；准备器确认 unit 与 recording_component.EXPECTED 一致。不会把未知服务定义装进包。用一次性测试密钥完成现有签名格式的验签、逐文件摘要验证，并确认改动解码库后拒绝验收。这份打包报告保留当时提交的文件计数与源码摘要，不代表后续新增维护接口的安装验收。尚未据此声称现役冻结维护 worker 已支持录音升级／回退。

## Linux 隔离构建

在已有 ARM64 编译环境、无外网的隔离容器里运行；编译器与 libc/libm 为预装依赖，脚本不在线下载：

    python3 -B scripts/build-recording-decoder.py --output /tmp/new-dmr-decoder
    python3 -B scripts/prepare-recording-application.py --decoder-build /tmp/new-dmr-decoder --output /tmp/new-recording-application

output 是新的 dmr_dashboard 目录。第二步只整理源码和已验证构建文件；不签名、不安装、不写配置、不启动采集。已存在输出拒绝覆盖，符号链接拒绝收集，错误架构／ABI／摘要或缺失许可拒绝生成；本地录音配置、WAV／AMBE／PCM、抓包和日志也拒绝混入源码目录。中途写入失败会保留 .recording-build-incomplete 标记，现有签名打包器拒绝此目录；不能把残缺目录当成功结果继续使用。

目录内包含：

- vocoder/libdmr-audio.so 与 build-result.json；
- vocoder/source/ 的完整解码源码、构建脚本、固定第三方来源与许可；
- recording-component/ 的安装脚本、固定 unit/tmpfiles 和摘要清单；
- 当前管理应用与录音／回放代码。目录不包含实际录音、账号配置或正式签名密钥。

实际安装到隔离测试镜像后，可用包内脚本代替外部工作目录脚本：

    sudo python3 -B /opt/dmr-dashboard/dmr_dashboard/recording-component/install-recording-component.py

这条安装命令要求已验证且声明 recording_maintenance_schema=1 的独立维护运行时，以及匹配的应用接口；真实现役运行时升级方案尚未提供。安装仍须在测试设备执行并验证；本轮打包测试未运行 systemd 安装或热更新。安装器保留原录音开关和授权配置：新配置默认关闭，已有明确启用配置会恢复相应采集。启停／关闭后回放的行为以及数据保留方法见 [录音开发说明](recording-development.md)。未知 unit 不覆盖，Host／Gateway 不由该脚本重启。

## 复现打包集成检查

使用本地已准备好的 dmr-recording-build-cxx:arm64 工具镜像，下面是 Linux shell 示例。新输出目录仅保存合成 WAV、构建文件和一次性测试签名产物，不能作为正式更新包上传到现役设备：

    mkdir -p /tmp/dmr-recording-package-evidence
    docker run --rm --network none --platform linux/arm64 --cpus 2 --memory 768m --mount type=bind,source="$PWD",target=/project,readonly --mount type=bind,source=/tmp/dmr-recording-package-evidence,target=/results -w /project -e PYTHONPATH=/project/dashboard:/project/tests -e DMR_RECORDING_PACKAGE_TEST=isolated dmr-recording-build-cxx:arm64 python3 -B scripts/test-fixtures/recording-package-selftest.py --output /results/attempt1

fixture 要求显式 opt-in、ARM64 和仅 loopback 网络；不执行系统安装、服务命令、重启或实际空口抓包。保存 result.json，检查全部 10 项结果。121 项回归测试还需启用 DMR_RECORDING_BUILD_TEST=isolated，并使用 [完整录音测试](recording-development.md) 的原生库／合成向量及隔离权限参数。

## 剩余集成

当前准备器没有把库伪装成 Host／Gateway 核心组件，也不改硬件支持清单；平台／系统约束仍由正式包中的软件清单和维护运行时控制。现役升级前，需要验证维护流程能在写入和归档空闲后停止独立录音组件，将 Python 代码与共享库作为同一应用树切换，恢复配置、权限、准备服务与队列，并在失败时恢复旧应用、库和服务。旧应用不支持录音时应明确保留配置／WAV／索引／待传任务、停用不兼容组件；不能只回退 Python 而留下新服务继续运行。

版本更新功能仍按用户要求放在后面，保留 Stable／Dev 两条渠道。实际 Pi 5 录音开销、真实 RF 双向、E8628i TS1／TS2 人声及厂商信令兼容性仍未验收。


## 后续现役前置验证

[系统录音协调运行时序号2已安装](validation/runtime-system-coordinator-live-installed.md)，并完成[实际 Pi 的非 root 原生解码兼容检查](validation/recording-pi-decoder-preflight.md)：合成120帧产生的 WAV 与 ARM64 参考完全一致，服务实例保持。此结果覆盖前文“现役运行时方案尚未提供”的历史状态；应用仍0.1.2-dev.3，录音组件尚未安装，真实 E8628i 语音和回放验收仍未完成。


## dev.6 配套应用准备

应用源码版本更新为0.1.2-dev.6，独立准备目录包含329份与当前管理应用源码逐字节一致的文件、解码库和21份对应源码／许可输入；测试签名清单共360文件。接口、Python语法及临时测试密钥验签通过，默认录音关闭、授权为空、NFS关闭、容量256 MB，包不含Host／Gateway二进制。[准备检查](validation/recording-fixtures/recording-app-dev6-prepared.json)。这一步未消费正式应用序号、未签生产包或替换现役应用；现役仍dev.3，后续正式签名与热更新必须另验。


## dev.6 现役应用已更新

后续序号8候选因缺少已受管理原生组件被安装前保护拒绝，未提交任务；序号9完整包保留与现役完全一致的Host/Gateway后，已通过固定systemd入口更新成功，全部362文件及权限独立审计通过。无线、Netdata和账户配置保持，管理/OLED按流程恢复。现役应用现为dev.6，录音组件仍未安装或启用。[最新实机记录](validation/recording-app-dev6-live.md)覆盖前文“现役仍dev.3”和“尚未生产签名”的历史状态。
