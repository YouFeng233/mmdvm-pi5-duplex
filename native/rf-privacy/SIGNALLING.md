# 实验性隐私信令适配器

`PrivacySignalling.hpp/.cpp` 把离线加密组件接到固定 Host 的编码器上：生成隐私语音 LC、PI header、嵌入 LC 与 Burst F 算法/Key ID。现由独立的[实验 Host 队列](QUEUE.md)调用，**管理员配置已在隔离环境接入，尚未进入已发布镜像，也未安装到实际树莓派。**

## 实现

`privateLc` 只接受明文语音组呼/私呼 LC，保留地址、组呼/私呼类型及原有服务选项，设置 FID 0x10 与服务选项的隐私位 0x40。已有隐私标志的输入会拒绝，避免重复加密。`fullPrivateLc` 调用 Host 的 RS/BPTC/Slot Type/同步编码，产生语音头或结束 LC。

`privacyHeader` 生成类型 0 的 PI 突发：算法 0x25、FID 0x10、八位 Key ID、大端 32 位 MI、大端 24 位目标，以及带 0x6969 掩码的 CRC-CCITT；再交给 Host BPTC、Slot Type 和 BS 数据同步编码。PI 的外层编码及 CRC 掩码由 [ETSI TS 102 361-1](https://www.etsi.org/deliver/etsi_ts/102300_102399/10236101/02.07.01_60/ts_10236101v020701p.pdf)规定；厂商负载布局不是该公开标准定义的通用 AES 互通保证。目标字段采用 [dmrgo v2.1.0 的公开 PI 解释](https://github.com/USA-RedDragon/dmrgo/blob/v2.1.0/v2/layer2/pdu/pi_header_decode_gen.go)，同时与固定 RadioFoundry 布局比较；不同手台和实际目标仍须互通验证。

`voiceSignalling` 只改中间 48 位，保留三帧 AMBE 语音载荷：A 写 BS 音频同步，B–E 写四片嵌入 LC，F 写算法/Key ID 字段。低级接口接受已准备的九字节 LC，因而也能保留 Talker Alias 的 FLCO 4–7 负载；实验适配器沿用 Host 选择的辅助负载，本地生成别名已在最终串口验证，来自网络的别名优先级仍待验证，不把任意九字节往返当作别名文本互通。

这里区分两个不同的 PI 名称：ETSI 9.3.2 的 EMB PI 位是抢占/功率控制指示，并非语音隐私开关。适配器为本逻辑信道的嵌入信息保持该位为 0。此选择也与 [RadioFoundry 对 AES 空口 EMB 的观察](https://radiofoundry.org/docs/spec/modem-hrc7000)相符。隐私由 LC 服务选项及独立 PI header 宣告。

Burst F 采用固定 MIT [RadioFoundry FEC 参考](https://github.com/RadioFoundry/RadioFoundry/blob/a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783/core/dmr/fec/dmrFec.c)的互通约定：Key ID 与算法低三位形成十一位信息，Hamming 行扩为偶校验十六位，再复制、交织到三十二位。算法 0x25、Key ID 1 的已知字段为 `0x44428881`。这与 AMBE 帧中的下一超帧 MI 片段是两组不同的信令，都必须正确产生。

参数非法、重复隐私输入或编码异常返回 false 并清空输出；Host 接入时仍须原子地检查整个通话和所有步骤，不得忽略失败或回退明文。低级信令函数本身不会加密语音，必须在语音加密成功后使用。

## 验证

[ARM64 结果](../../docs/validation/rf-privacy/privacy-signalling-arm64.json)通过：

- 384 种组合：16 个色码、4 个目标、组呼/私呼、Key ID 0/1/255。
- 768 个完整 LC、384 个 PI header、2304 个语音突发，与独立参考 CRC/RS/BPTC/Slot Type/EMB/嵌入 LC/Burst F 编码逐字节一致。
- Host 解码器可回读完整 LC、地址、类型和色码，独立参考可回读 PI，嵌入 LC 可重组。
- 四类 Talker Alias LC 负载保留、声音载荷不被信令改写、输入输出别名及错误输出清空。
- 两次实际持久预留，分别生成 LC/PI、两个超帧的语音密文和信令、结束 LC，再解密核对。迟入 MI 占用的四个未保护语音位按已记录掩码处理，不声称全部语音参数无损。

测试实际链接固定 Host 编码器和独立 RadioFoundry 编码器，不用同一个编解码函数的往返代替跨实现对比。UBSan 覆盖本项目适配器、语音转换、MI 预留和夹具；上游 Host 与外部 C 对象未加 sanitizer。固定版本和逐文件哈希位于 `vendor/radiofoundry-ambe/signalling-reference.json`，原有参考清单保持不变。测试的钥、地址与语音为合成夹具。

在现有离线参考目录、固定 Host 源码包及 `mmdvm-rf-privacy-test:dev` 环境中：

```sh
docker run --rm --network none --platform linux/arm64 \
  -v "$PWD:/project:ro" -v "/absolute/source-bundle:/sources:ro" \
  -v "/absolute/reference:/reference:ro" \
  -v "/absolute/signalling-reference:/signalling-reference:ro" \
  -v "/absolute/results:/results" mmdvm-rf-privacy-test:dev \
  python3 /project/scripts/test-privacy-signalling.py \
  --source-bundle /sources --reference /reference \
  --signalling-reference /signalling-reference \
  --output /results/privacy-signalling-arm64.json
```

完整参考仓库固定到上述提交并关闭 Git 换行转换时，可为两个 reference 参数使用同一目录；额外 FEC/LC 文件均在该仓库中。Host 源码归档、补丁及参考文件都必须匹配清单，才开始编译。依赖说明见 README。

## 剩余工作

上述报告是三个组件与编码器的独立验证；实验 Host 最终串口队列的验证范围单独记录在 [QUEUE.md](QUEUE.md)。网络已有辅助 LC 的优先级调度、管理员真实服务联调、重载与停止处理，以及实体存储断电和真实手台互通仍待完成。当前不向实机安装或发射，也不宣称 Motorola、Hytera、AnyTone 已经互通。
