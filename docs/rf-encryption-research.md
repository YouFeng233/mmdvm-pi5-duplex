# 默认关闭的可选射频加密：研究记录

用户明确要求保留为可选功能；首要链路是 BM 明文 → 树莓派加密 → 双工板 → 手台。**当前热点尚未实现，Preview 8 不包含这项功能。** 不以密码输入框或加密帧透传代替实际转换。

已固定 RadioFoundry 的 MIT 参考实现到 `a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783`，在独立 ARM64 容器运行其原生 AES 测试，结果全部通过：[命令、哈希与范围](validation/preview-8/aes-reference-native.json)。包括 AES 标准向量、其已知抓包向量、帧往返、TX、迟入和 MI 序列预留；这些是参考实现测试，不是本项目手台互通证据。

可研究的第一种算法是 DMRA AES-256（PI Algorithm ID `0x25`）。处理对象是已编码的 AMBE 参数和信道纠错，参考模块不需要将语音解码为 PCM 再转码。MMDVM 集成仍需正确抽取/重组突发、产生隐私信令并管理时隙状态。

后续集成需要完成：

- 在 Host 网络下行到射频路径接入；关闭时不改变原来的字节与转发行为。TS1/TS2 加密状态独立，处理来话起止、迟入、丢包和 Talker Alias。
- 正确生成 LC 隐私标识、PI header、逐超帧密钥流及迟入信息，不能只改语音字节。
- 同一密钥下保证初始化状态不重用；跨通话、时隙、重启与掉电的序列预留和持久化要有验证。不能用固定 IV，也不能因加密失败回退明文。
- 密钥仅经认证管理员配置；私有文件权限、空白保留、显式删除、公开API与日志不泄露；开启但缺少可用密钥时拒绝该加密发射。
- 先用纯虚拟 modem/网络路径验证实际输出帧，再在用户方便且符合现场许可条件时用手台验证。当前不向实机安装参考代码，不触发发射。
- 反向“加密手台 → 解密 → 明文 BM”是另一条路径，不能因下行完成就宣称上行也可用。

用户提供型号为 Motorola XiR E8268i、Hytera G36、AnyTone AT-D878UVII Plus。AnyTone 厂商明确列出 AES256；另两台的实际算法/功能授权与三方互通均未确认。摩托罗拉型号暂按用户所述记录，不直接套用 E8628i 的资料。

参考：[固定版本 AES 源码](https://github.com/RadioFoundry/RadioFoundry/blob/a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783/core/dmr/dmrAes.c)、[原生测试](https://github.com/RadioFoundry/RadioFoundry/blob/a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783/tests/host/dmrAesTest.c)、[MIT 许可证](https://github.com/RadioFoundry/RadioFoundry/blob/a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783/LICENSE)、[AnyTone 产品资料](https://www.anytone.net/video/products-detail-935380)。所在地/频段和许可条件另行核对；地区选择本身不代表发射许可。
