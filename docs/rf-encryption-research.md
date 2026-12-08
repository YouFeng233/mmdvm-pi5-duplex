# 默认关闭的可选射频加密：研究记录

用户明确要求保留为可选功能；首要链路是 BM 明文 → 树莓派加密 → 双工板 → 手台。**现机尚未接入该功能，Preview 9 不含射频加密；[Preview 10 development](preview-10.md)已作为默认关闭的实验功能发布。** 不以密码输入框或加密帧透传代替实际转换。

已固定 RadioFoundry 的 MIT 参考实现到 `a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783`，在独立 ARM64 容器运行其原生 AES 测试，结果全部通过：[命令、哈希与范围](validation/preview-8/aes-reference-native.json)。包括 AES 标准向量、其已知抓包向量、帧往返、TX、迟入和 MI 序列预留；这些是参考实现测试，不是本项目手台互通证据。

可研究的第一种算法是 DMRA AES-256（PI Algorithm ID `0x25`）。处理对象是已编码的 AMBE 参数和信道纠错，参考模块不需要将语音解码为 PCM 再转码。MMDVM 集成仍需正确抽取/重组突发、产生隐私信令并管理时隙状态。

本项目现已实现独立的实验性 [33 字节语音突发转换模块](../native/rf-privacy/README.md)，使用 OpenSSL EVP AES-256/OFB 与固定 MIT AMBE FEC。ARM64 离线检查通过：[报告](validation/rf-privacy/voice-primitive-arm64.json)。包括 FIPS-197 C.3、72 组独立实现交叉、28 个公开测试抓包突发固定校验与 18 组迟入信令；中间 48 位同步/EMB 保留，非法位置及可检测的不可纠错输入清空输出。UBSan 覆盖本项目 C++ 与测试夹具，外部 C 对象未加 sanitizer。测试钥为公开的丢弃向量，不是生产密钥。

这一步实际实现了参数位加密与迟入 MI 嵌入，但不等同于完整通话或手台互通：这份初期报告完成时，组件尚未接入Host通话/队列或管理员配置；后续接入、服务联调与镜像验证见下文，现机仍未安装或发射。参考抓包的解密校验与合成输入的 TX 参考比对是不同检查，不宣称逐字节复现所有实测射频行为。

独立 [MI 持久预留组件](../native/rf-privacy/MI_STATE.md)现已实现：同密钥共享私有日志、跨进程/线程稳定锁、提交前持久消耗连续区间、HMAC 校验、建立标记及有限周期耗尽拒绝。[ARM64 证据](validation/rf-privacy/mi-allocator-arm64.json)覆盖 24 个并发进程、24 个并发线程、11 个进程崩溃点、10 组同步失败、磁盘/随机源故障、9 种状态错配/损坏及临时名碰撞。它不把密钥原文写入日志。其保证限于保留的同一本机私有日志，整套旧快照回滚或其他设备并不由此协调；真实 TF 卡断电仍待测。

新增 [Host 信令适配器](../native/rf-privacy/SIGNALLING.md)已生成隐私 LC、PI、嵌入 LC 和 Burst F；[ARM64 跨实现报告](validation/rf-privacy/privacy-signalling-arm64.json)通过 384 种组合、768 个完整 LC、384 个 PI 和 2304 个语音突发。两个持久预留通话的 MI→密文→信令→解密核对也通过。这份独立报告只覆盖真实 Host 编码器；随后另有实际 Host 队列验证，范围见下文。辅助 LC 的负载运输不等同于手台别名互通。

实验 Host 已单独构建，并通过[最终串口队列验证](validation/rf-privacy/host-wire-arm64.json)：关闭时 276 个输出帧与原核心完全一致；双时隙网络下行和 RF 本地重复真正加密；同时来话、缺帧/重复、无头迟入、持久 MI 重启和五类错误配置均通过。[实现与命令](../native/rf-privacy/QUEUE.md)。这份早期报告完成时未安装现机或公开镜像；当前开发镜像的接入结果见[Preview 10](preview-10.md)。

后续正式集成需要完成：

- 扩展 Host 故障覆盖：网络已有 Talker Alias 的优先级、串口 abort 失败、进程强制停止/重载及连续长通话；现有检查不能代替这些场景。
- 验证真实板卡的发送时序和手台语音；虚拟串口完整密文回读通过不能代替实体设备验收。
- 补真实存储断电与生产密钥生命周期验证；现有预留已按通话上限接入，但不能把进程重启测试当作真实断电证明。
- 密钥仅经认证管理员配置；私有文件权限、空白保留、显式删除、公开API与日志不泄露；开启但缺少可用密钥时拒绝该加密发射。
- 保持实验构建与正式产物分离，在管理员流程及测试就绪后，再安排实机验证。当前没有向实机安装实验核心或触发发射。
- 反向“加密手台 → 解密 → 明文 BM”是另一条路径，不能因下行完成就宣称上行也可用。

用户提供型号为 Motorola XiR E8268i、Hytera G36、AnyTone AT-D878UVII Plus。AnyTone 厂商明确列出 AES256；另两台的实际算法/功能授权与三方互通均未确认。摩托罗拉型号暂按用户所述记录，不直接套用 E8628i 的资料。

参考：[固定版本 AES 源码](https://github.com/RadioFoundry/RadioFoundry/blob/a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783/core/dmr/dmrAes.c)、[原生测试](https://github.com/RadioFoundry/RadioFoundry/blob/a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783/tests/host/dmrAesTest.c)、[MIT 许可证](https://github.com/RadioFoundry/RadioFoundry/blob/a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783/LICENSE)、[AnyTone 产品资料](https://www.anytone.net/video/products-detail-935380)。所在地/频段和许可条件另行核对；地区选择本身不代表发射许可。

同一实验二进制的[扩展回归](validation/rf-privacy/host-wire-extended-arm64.json)已补网络下行队列实际溢出、网络看门狗、1 秒超时及各自的新通话恢复；两个时隙本地生成的 31 字符别名也已从最终密文串口帧完整回读。全部场景共核对 402 个突发。队列溢出会抑制剩余语音，但已进入 modem 缓冲区的密文前段仍可能在恢复时发出；这不是完整撤回呼叫的证明。实体停止时序和网络已有别名优先级仍待验证。

后续 [abort 修复回归](validation/rf-privacy/host-abort-arm64.json)改为在溢出或首次转换失败时同时清空 Host 时隙/CModem 软件队列并发送 abort。网络与 RF 两个来源、两个时隙均验证恢复后无旧语音；中止通话的 MI 预留仍持久消耗，RF 明文 BM 上行继续完整。修复版共回读 444 个语音突发。此前“缓存前段恢复后发出”的描述仅对应历史构建；真实硬件停止时序仍未验证。

[管理员配置](rf-privacy-admin.md)现已接入独立表单与固定文件事务，默认关闭；75 项应用测试中 73 项通过、2 项环境跳过，15 项浏览器交互检查通过。新核心加入未完成事务的启动保护，并由管理员写入器生成实际 Host 能读取的密钥／配置，两个时隙回读通过；最新完整串口回归共 468 个突发。这份早期管理员报告完成时尚未发布镜像；后续真实systemd改密钥见下文。当前已发布开发镜像，现机未热更新，真实断电及手台互通仍待验收。

[ARM64 真实 systemd 联调](rf-privacy-systemd-test.md)已通过 19 项检查：权限受限控制器与实际 `mmdvm` 用户执行启停、轮换、停用删除和失败回滚；密钥替换中途杀掉控制器后自动恢复。进程中断不等同于真实断电，仍需实体板卡与手台验收。联调同时修复了中断 RPC 被误报为配置参数错误的问题，新的应用回归为 77 项（75 通过、2 项环境跳过）。

[Preview 10 development](preview-10.md)已加入该实验核心，默认关闭、无预置密钥；77项镜像内应用、30项出厂、80项完整桌面冷启动检查全部通过，并已核对公开下载附件。该发布不补足真实板卡、手台互通或物理断电证据。

后续对同一发布核心的[串口abort整帧EIO专项](rf-privacy-abort-failure-test.md)补上网络/RF来源和两个时隙，共四组：无旧软件队列语音补发、预留不回收、另一时隙和后续通话正常。144个密文突发解密及480个明文上行突发核对通过。仍不覆盖部分写入、持续故障和硬件停止时序。
