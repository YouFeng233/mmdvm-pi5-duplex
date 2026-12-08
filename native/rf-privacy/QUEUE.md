# 实验 Host 最终射频队列

此分支提供独立构建入口，已接入隔离验证的[管理员密钥设置](../../docs/rf-privacy-admin.md)，未安装到现机或已发布镜像。Preview 9 保持原明文核心。手台互通、真实双工板时序和 TF 卡断电恢复仍未验证。

`QueueCipher` 位于 Host 最终 RF/网络发送队列之前。每个时隙分别维护 RF 本地重复与网络下行通话状态；所有实例以同一个私有目录按密钥持久预留 MI，先消耗整个通话预算，再输出密文。

- 未设置或显式 `PrivacyEnable=0` 时绕过适配器，保留原队列路径。
- 开启后，将明文 LC 转换为隐私 LC，在首个 A 突发之前插入 PI，并按实际输出的 A–F 次序加密。提前到来的 A 先补齐当前超帧；上游漏掉 A 时补发加密静音 A。
- 保留非语音辅助嵌入 LC 的负载。Talker Alias 的完整调度与手台显示仍须另行验证。
- RF 明文上行继续原路径到 BM，本地重复发射经过加密。已带隐私标志或 PI 的 RF 上行被拒绝；本版不提供反向解密。
- 密钥、持久预留、编码或位置预算失败时丢弃该通话输出，不回退明文；队列容量不足或转换失败时清空时隙与 CModem 软件队列、向对应时隙发送 abort，并中止当前转换。空闲帧仍可通过。

## 开发配置与密钥

以下是实验 Host 的开发接口，尚无面向用户的安装入口：

```ini
[DMR]
PrivacyEnable=0
PrivacyKeyFile=/etc/mmdvm-dmr/RFPrivacy.key
PrivacyStateDirectory=/var/lib/mmdvm-dmr/privacy
```

开关严格接受 `0`/`1`。密钥文件为 41 字节：ASCII `DMRAES1` 后一个换行字节、一个 Key ID 字节、32 字节 AES 密钥。必须是绝对路径、当前 Host 用户所有、0600、单硬链接的普通文件，不允许最终路径为符号链接。密钥仅在启动配置时加载；更改或撤销密钥需要停止／重启 Host。管理员控制流程现在会停止 Host，完成写入后恢复其原运行状态，不能仅删除文件。

状态目录须由 Host 用户所有且权限 0700。两个时隙与两个来源必须共用同一目录。不要删除或回退 MI 日志；跨设备和重刷后重复使用同一密钥需要额外的密钥生命周期设计，详见 [MI 状态约束](MI_STATE.md)。

## 构建和验证

`scripts/build-privacy-host.py` 在无网络 ARM64 容器内校验固定 Host 源码归档和基础补丁，生成并核对 `patches/host-rf-privacy-experimental.patch`，再编译所有本项目模块。原有发布构建不自动应用该实验补丁。输出包含二进制 SHA-256、每个原生源文件 SHA-256、补丁 SHA-256 和能力报告。

`scripts/test-privacy-host.py` 使用原核心与实验核心、私有 PTY 双工板及本地认证假主服务器，回读最终串口帧。它只使用公开测试密钥与合成电台身份，不访问真实射频或 BM。测试完成前不应把构建成功视为端到端验证通过；测试报告还应分别标明管理员 UI、真实硬件与手台互通未验证。

本地示例（目录均需预先准备；不是现机安装命令）：

```sh
docker run --rm --network none --platform linux/arm64 \
  -v "$PWD:/project:ro" -v "/absolute/preview9-sources:/sources:ro" \
  -v "/absolute/preview9-core:/baseline:ro" -v "/absolute/privacy-build:/out" \
  mmdvm-rf-privacy-test:dev python3 /project/scripts/build-privacy-host.py \
  --source-bundle /sources --gateway-binaries /baseline --output /out --jobs 4

docker run --rm --network none --platform linux/arm64 \
  -v "$PWD:/project:ro" -v "/absolute/preview9-sources:/sources:ro" \
  -v "/absolute/preview9-core:/baseline:ro" -v "/absolute/privacy-build:/binaries:ro" \
  -v "/absolute/privacy-results:/results" mmdvm-rf-privacy-test:dev \
  python3 /project/scripts/test-privacy-host.py --source-bundle /sources \
  --binaries /binaries --baseline-binaries /baseline --output /results/host-wire-arm64.json
```

`preview9-sources` 包含固定 `host-<commit>.tar.gz`；`preview9-core` 包含原 Preview 9 Host、Gateway 和 `build-result.json`。容器镜像准备见[原语验证说明](README.md)。实验构建目录应与发布目录分开，不替换 Preview 9 的不可变产物。


## 已验证范围

[完整 ARM64 报告](../../docs/validation/rf-privacy/host-wire-arm64.json)通过，实验 Host SHA-256 为 `5044c2fb0b80ea48dabbb3de458dffbe2f78ff2a3ac27c2f35df14faec5b0683`。这不是实际 Pi 安装记录。

- 原 Preview 9、实验核心默认关闭和显式关闭各输出 276 个串口帧，逐字节完全一致；覆盖两个时隙的 RF 上行/本地重复和网络下行。
- 六个顺序加密场景、两个同时来话时隙与一次重启后的来话，共回读并解密 114 个最终语音突发；按实际输出次序核对 PI、MI、嵌入隐私 LC、Burst F 和语音参数。迟入 MI 使用的四个未保护语音位按原语验证约定屏蔽，不宣称全部 49 位无损。
- 同时 TS1/TG91 和 TS2/TG46001 使用不同 MI；测试中的全部通话 MI 不重复，Host 重启后继续持久分配。
- 丢帧/重复帧场景输出 18 个可解密突发；无网络头的迟入场景也通过。网络迟入补建的起始帧在开启时明确走网络加密状态，关闭时仍保留上游原路径。
- RF 明文上行语音参数保留；已隐私标记的 RF/网络输入拒绝；RF 白名单仍拒绝未录入身份。
- 缺少密钥、权限错误、格式错误、密钥符号链接和状态目录权限错误均无射频语音输出；非法开关值在打开 modem 前退出。

这里的解密回读复用本项目语音转换模块；底层密码和信令的独立实现交叉验证由前述原语报告提供。下述扩展报告补充了本地生成别名和网络来源的拥塞/恢复；来自网络的别名覆盖与停止调度、RF 来源拥塞和软件队列 abort 另由下节修复验证；进程强制终止及重载、管理员设置、真实板卡/手台和 TF 卡断电仍是未完成项。


## 扩展故障验证

[扩展 ARM64 报告](../../docs/validation/rf-privacy/host-wire-extended-arm64.json)使用相同实验 Host 二进制，重新运行此前全部检查，并加入以下实际 Host→Gateway→虚拟串口场景。报告保存本次测试脚本哈希；上面的初次报告对应上一版脚本，不覆盖其历史记录。

| 场景 | 方法与结果 |
| --- | --- |
| 网络下行拥塞 | 对每个时隙分别报告硬件发送空间为 0，再输入 240 个语音突发，实际触发 Host 队列溢出日志；无空间期间板口没有数据。恢复空间后，已进入 modem 队列的前段含 15 个可解密突发，PI 在语音之前，没有明文回退；溢出后被抑制的剩余语音没有继续输出。下一通 12 个突发及新 MI 正常。 |
| 网络看门狗 | 每个时隙都省略结束帧，观察到看门狗日志和隐私结束 LC；包括补静音的 30 个突发逐一解密通过，下一通恢复正常并使用新 MI。 |
| 网络通话超时 | 每个时隙设置 1 秒上限，持续输入 48 个突发；触发超时并只输出 15 个可解密突发，下一通正常恢复。 |
| 本地生成 Talker Alias | 两个时隙各输入 48 个突发；最终串口 B–E 可重组 FLCO 4/5/6/7 四类负载，独立按 7 位字符解析得到合成的 31 字符呼号/姓名；穿插的语音 LC 仍带隐私标志，语音解密通过。 |

扩展报告共解密核对 402 个最终语音突发，包含最初的常规场景。拥塞处理清空的是 Host 时隙队列，**不承诺撤回已进入 modem 缓冲区的密文前段**；该行为对应修复前的历史构建，下面的 abort 修复已覆盖软件缓存清理。上述结果不证明真实硬件的停止时序、手台别名显示、网络已有别名与本地别名的优先级或 RF 来源的同类故障。


## 当前 abort 修复

[修复版完整 ARM64 回归](../../docs/validation/rf-privacy/host-abort-arm64.json)使用实验 Host SHA-256 `45b403a24555df51d37a712e8bb37241452beec8da9b91caef11eeb91b1dfa30`，补丁 SHA-256 `c42fba2b138f055a5c07e239c8fcc3e3a034945794a444a6880fa9148d1dc6fe`。前两节报告保留其各自历史构建与脚本哈希，不将旧结果冒充当前构建结果。

转换首次失败或时隙队列溢出时，适配器现在同时：中止本通话加密状态，清空时隙队列，调用 `CModem::writeDMRAbort(slot)` 清除该时隙的软件发送队列，并发出串口 abort 命令。若串口写入失败则记录通用警告，当前通话仍不再输出语音，不会回退明文。失败日志不包含密钥。

本轮重新通过原有关闭状态、双时隙、迟入、缺帧、看门狗、超时、别名和错误配置检查，另有以下故障证据：

- TS1/TS2 的网络下行和 RF 本地重复，共四组真实队列拥塞。每组都在虚拟板空间为 0 时输入 240 个语音突发、实际触发溢出，并观察到本时隙两条 abort 命令（开通话一次，溢出一次）。恢复空间后没有旧语音或 PI/LC 输出；新通话的 12 个密文语音突发正常。
- 每次中止后，持久日志仍增加 502 个预留超帧位置；下一通话再增加 502，未回收被中止区间。
- RF 本地重复拥塞时，两个时隙各有 240 个明文语音突发完整到达假 BM 主服务器，语音参数不变，头部不带隐私标志；允许手台上行与本地密文重复各自处理。
- 全部场景共回读并解密 444 个最终语音突发；关闭状态仍与原核心的 276 个串口帧逐字节一致。

这些检查证明软件队列清理及串口命令发送，不证明硬件缓冲区在真实板卡上的停止时序，也不能撤回已经发到空口的数据。该历史报告尚未覆盖串口abort写失败；当前新增的整帧EIO专项见下文。部分写入/持续故障、进程强制终止、网络已有别名优先级及真实断电仍待验证。管理员UI和真实systemd联调已补充，手台互通未完成，现机未安装实验核心。


## 管理员配置与启动保护

[最新完整回归](../../docs/validation/rf-privacy/host-admin-config-arm64.json)对应实验 Host `90b8f6a24db77569dc46657d1fdf1f4693efa0c56f1c8dc765fff33a33ef7828`，补丁 `fd8bb61e934f2416e5edde41c31209a37ecd6f1a504e3b0e7d83a5c009454a1a`。新增 `privacy_transaction_guard` 能力，以及固定 `/etc/mmdvm-dmr/.RFPrivacy.pending` 的启动／重载保护；标记存在或无法确认不存在时，在读配置、打开 modem 前退出，能力查询仍可用。

完整回归保留前述检查，并验证管理员实际文件写入器生成的密钥和 Host INI；两个时隙各有 12 个最终密文突发正确解密，共回读 468 个突发。此次服务操作使用 dry-run，在启动测试 Host 前完成配置；报告中的 `admin_ui_integrated=false` 表示该串口脚本没有操作网页或真实服务，不能据此声称完整在线改密钥验收。网页及控制器分别有[应用／浏览器证据](../../docs/rf-privacy-admin.md)。

旧构建和旧脚本报告继续保留。该报告完成时尚未安装实机或公开镜像；后续systemd联调和默认关闭的Preview10开发镜像已完成。实机、真实断电、硬件停止时序、网络已有别名优先级和手台互通仍待完成。

[ARM64 真实服务联调](../../docs/rf-privacy-systemd-test.md)已补上 systemd 启停、用户权限和控制器进程崩溃后的原配置／密钥恢复，19 项检查通过。源镜像只读，实机与发布产物未变；硬件停止时序、物理断电和手台互通仍未验证。

## 中止命令写入 EIO 专项

[同一发布核心的四组故障验证](../../docs/rf-privacy-abort-failure-test.md)已补充网络/RF重复来源、TS1/TS2的一次性整帧EIO：软件缓存无旧语音补发，预留不回收，另一时隙与新通话正常，共144个密文语音突发正确解密、480个RF明文上行突发完整。只增加测试夹具和证据，不修改发布核心。部分写入、持续串口故障及真实硬件时序不在该专项范围内。

## 异常密钥路径及时拒绝

后续[管道阻塞修复](../../docs/rf-privacy-key-loading.md)为打开密钥增加O_NONBLOCK，仍只接受合规正规文件。20个原生输入检查和612突发的完整Host回归通过，FIFO配置下确认Host实际处理并拒绝来话。该修复核心为878498f8…，已收录默认关闭的Preview11开发镜像并发布，现机尚未安装；不要把其结果当成原Preview10核心已经包含此修复。
