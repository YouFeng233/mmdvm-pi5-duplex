# 实验性 DMRA AES-256 语音突发转换

此目录是离线开发模块，**没有接入 Host、网页设置或任何已发布镜像**。当前实际通联继续使用原有明文路径。本模块不是完整可用的射频加密功能。

`BurstCipher.hpp/.cpp` 提供完整 33 字节 DMR 语音突发的参数位转换。AES 使用系统 OpenSSL EVP 的 AES-256/OFB；AMBE FEC 来自固定 MIT 参考，来源与许可证在 `vendor/radiofoundry-ambe`。DMRA AES-256 的 PI Algorithm ID 是 `0x25`，PI 等信令由独立 [Host 编码适配器](SIGNALLING.md)生成，仍未接入 Host 事件循环。

处理步骤：

1. 由非零 32 位 MI 和超帧序号展开 128 位 IV；超帧范围 0–8191，每超帧 A–F 六个突发。
2. OFB 每超帧跳过最初 16 字节，三帧各取 7 字节，每帧使用前 49 位密钥流。
3. 从 264 位突发取出 216 位 AMBE 帧，纠错解码后变换 49 位参数，再重建 FEC。保留中间 48 位同步/EMB。
4. TX 的 `encryptBurst` 还写入下一超帧 MI 的迟入信令；它按参考布局替换每帧四个未纠错语音位。因此不把带迟入信令的全部 49 位宣称为无损往返。

`transformBurst` 是不加迟入信令的对称底层操作，供验证使用。`encryptBurst` 是 TX 操作。两者支持输入/输出同一缓冲区；非法位置、OpenSSL 失败、可检测的不可纠错 C0 输入均返回 false 并清空输出，不返回部分密文或原明文。调用方必须在失败时丢弃该加密发送。密钥流和本地工作缓冲做尽力清理，不宣称所有第三方代码的栈副本均已清除。

语音转换函数本身不分配 MI、不管理密钥文件和时隙、不生成 LC/PI，也不证明一个密钥正确；OFB 本身没有密钥认证。直接以固定 MI 重复调用不能作为安全发送方案。

独立 [MI 持久预留组件](MI_STATE.md) 已实现按密钥的原子日志、并发锁和预先持久消耗，并经过进程崩溃及 I/O 故障验证；尚未接入实际时隙与通话。

接入固件前仍须完成：将持久预留接入实际通话与双时隙并验证真实存储断电恢复；验证 LC/PI 与 Burst F 在实际发送队列中的行为；将已验证的信令适配器接入实际 Host；逐时隙通话、迟入、缺帧与队列处理；管理员密钥存储与不泄露 API；真实 Host→虚拟板完整密文路径；手台兼容性验证。当前没有安装或启用入口。

## 验证

`scripts/test-rf-privacy.py` 在断网 ARM64 容器中编译模块，对本项目 C++ 和 C++ 测试启用 UBSan；外部 C 参考与 FEC 对象不在该 sanitizer 覆盖范围。检查包括 FIPS-197 C.3、独立 AES 参考逐字节交叉、固定抓包校验、迟入信令、同步区保留、缓冲别名及错误输出清零。抓包与钥来自 MIT 参考的公开测试向量，绝非生产密钥。

先准备参考仓库的精确字节（关闭 Git 换行转换），再复制本仓库固定的文件清单：

```sh
git -c core.autocrlf=false clone https://github.com/RadioFoundry/RadioFoundry.git /absolute/reference
git -C /absolute/reference -c core.autocrlf=false checkout a4b7d594fcb15f3c8d8ff6f99311c251f1bcf783
cp vendor/radiofoundry-ambe/reference-manifest.json /absolute/reference/reference-manifest.json
docker build --platform linux/arm64 -t mmdvm-rf-privacy-test:dev \
  -f containers/Dockerfile.rf-privacy-test .
docker run --rm --network none --platform linux/arm64 \
  -v "$PWD:/project:ro" -v "/absolute/reference:/reference:ro" \
  -v "/absolute/results:/results" mmdvm-rf-privacy-test:dev \
  python3 /project/scripts/test-rf-privacy.py \
  --reference /reference --output /results/voice-primitive.json
```

测试核对全部参考文件和 vendored FEC 的 SHA-256 后才编译。构建基础镜像沿用项目 `containers/Dockerfile.build` 的 `mmdvm-dmr-builder:dev`。本模块不需要串口、I²C、真实 BM 账户或生产密钥。
