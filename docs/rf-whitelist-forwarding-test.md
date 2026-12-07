# RF 白名单完整转发测试

`scripts/test-rf-forwarding.py` 使用发布构建的真实 ARM64 MMDVM-Host 和 DMRGateway，验证虚拟串口输入是否通过两层程序到达本地假主服务器。它不连接现机串口，不发射，也不连接真实 BrandMeister。

程序强制要求网络接口仅有 `lo`，应在全新 `docker run --network none --platform linux/arm64` 容器中运行。项目、固定源码包和核心程序目录只读挂载；结果目录单独可写。测试不读取生产设置或真实网络凭据。

## 检查范围

- 从 `upstream.lock.json`、源码包清单和 `build-result.json` 核对固定提交、源码归档 SHA-256、DMR 专用补丁与两个实际可执行文件哈希。
- 用固定上游编码器生成可解码的 CSBK 唤醒、语音 LC 头、静音语音突发和结束帧。Host 保持 `Duplex=1`、双时隙启用及出厂网络抖动参数。
- 虚拟板完成 UART 版本、配置、频率、状态和发射状态交互；PTY 控制线兼容层只处理 `/dev/pts/` 的 DTR/RTS ioctl。每次射频突发结束发送对应时隙的同步丢失通知，模拟 Host 协议要求的接收结束事件。
- 假主服务器执行真实 Homebrew 登录盐值/密码摘要校验、配置确认及心跳；上行断言在主服务器接收端执行。
- 白名单开启时，未录入 ID 不得唤醒空闲双工 Host。录入 ID 唤醒后，TS1/TS2 分别测试录入 ID、未录入 ID 和未录入的本机 ID。放行时核对来源、时隙、语音头、语音同步突发和结束帧；拒绝时不得有任何转发，且须有 Host 对应拒绝日志。
- 白名单关闭时，以此前被拒绝的同一 ID 唤醒，再重复相同的两个时隙输入，确认恢复转发。
- 在开关两种状态下，从假主服务器向两个时隙注入未录入 ID 的网络来话，在虚拟板输出端解析实际 DMR Slot Type 与 LC，核对来源/目标并确认没有反射回上游。白名单只限制射频来源，不限制网络来话。

使用合成呼号 `TEST1`、ID 1000001/1000002/1000999、TG91 和测试专用密码。编码器的语音突发是静音，只证明数据转发，不能据此宣称音质或真实手台互通通过。

## 本轮结果

[ARM64 实际转发记录](validation/preview-9/rf-forwarding-arm64.json)：12 组射频来源/时隙/开关组合、4 组网络下行、未授权待机唤醒拒绝及关闭后的同 ID 唤醒全部通过。允许的每组上行收到语音头、静音语音突发和结束帧各一帧；拒绝的每组零转发。每组下行在虚拟板输出解出 3 个来源/目标一致的语音头，且没有上游反射。

这是 Preview 9 发布后针对相同哈希核心程序补做的验证；未修改已发布镜像或标签，也不表示现机已换成新核心。

## 运行

先按现有构建流程准备已校验的固定源码包和 ARM64 核心输出。构建环境需要 g++、gcc、git、Python 3、Mosquitto；`mmdvm-dmr-builder:dev` 包含这些工具。在仓库根目录，例如 Linux/Docker 环境：

```sh
docker run --rm --network none --platform linux/arm64 \
  -v "$PWD:/project:ro" \
  -v "/absolute/source-bundle:/sources:ro" \
  -v "/absolute/core-output/dmr:/binaries:ro" \
  -v "/absolute/test-results:/results" \
  mmdvm-dmr-builder:dev \
  python3 /project/scripts/test-rf-forwarding.py \
  --source-bundle /sources --binaries /binaries \
  --output /results/forwarding.json
```

每次运行先清除指定的旧结果，只有全部断言通过才写入 `passed: true`；失败时输出诊断文件供定位。退出时终止测试 Host/Gateway/MQTT 并关闭虚拟串口和套接字。

## 验收边界

本测试补充原生 500 ID 策略检查与 RF/网络方向源码审查。它覆盖真正的 ARM64 串口解析、双工唤醒、来源过滤、Host/Gateway 转发和网络下行输出，不替代 BI7JTA 实板、天线、真实 BM 会话、语音音质、实际手台上行或七英寸屏幕验收。不同 RF 来源同时争用同一时隙，以及完整迟入语音重建，也不在此测试范围内。
