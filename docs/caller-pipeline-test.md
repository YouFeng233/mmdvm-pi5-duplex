# 来话显示链路测试

`scripts/test-caller-pipeline.py` 在完整白名单转发测试上连接生产 MQTT 订阅器、生产 `IdentityLookup`、生产 `State` 与真实 HTTP handler，然后用 HTTP 返回的状态调用生产 OLED 渲染器。Host、Gateway、MQTT、SQLite 和 HTTP 均真实运行；事件由虚拟板/假主服务器输入的实际 DMR 帧触发，不直接向状态对象注入通话事件。

该脚本复用 `test-rf-forwarding.py` 的固定源码、补丁和可执行文件哈希检查，以及全部 12 组上行/4 组下行对照。单独运行原转发脚本的方式保持兼容。

## 附加检查

- 真实 MQTT 的射频/网络开始、结束事件，经身份 SQLite 与网页 `/api/state` 后保留正确的来源 ID、呼号、登记国家、时隙及目标。
- 未录入资料的 ID 保留十进制 ID，姓名和国家为空；不把其他用户资料误配给未知用户。
- 白名单拒绝的射频 ID 不进入活动 Caller。
- 白名单关闭场景中，TS1 的 TEST1/TG91 和 TS2 的 TEST2/TG46001 同时活动。结束 TS1 后 TS2 继续活动；再结束 TS2，两者都成为上次通话。
- 两个时隙网络下行结束后不保留虚假的 LIVE 状态；历史记录来自实际核心结束事件。
- 从同一 HTTP 服务取得国家字典和澳大利亚/中国 SVG，核对登记国家到本地资源的映射。此项不等同于浏览器 DOM 实际显示。
- 用实际 HTTP 快照生成 128×64 OLED 画面，保存同时活动、单时隙继续活动及上次通话图；本项不打开 I²C，也不替代实屏核对。

呼号、姓名、登记国家、IP `192.0.2.1` 和温度 46°C 都是显示夹具。身份资料通过 SQLite 正常查询；系统 IP/温度由测试设置，不宣称来自真实 Pi 传感器。OLED 图不含 BM 凭据。

## 本轮结果

[ARM64 报告](validation/preview-9/caller-pipeline-arm64.json)通过。白名单开启/关闭分别观察到 12/20 条真实核心 DMR 事件；相应历史记录为 4/10 次结束通话。未授权射频拒绝不进入活动 Caller；未知身份保留数字 ID；双时隙同时活动及独立结束通过。

OLED 软件渲染证据：[同时活动](validation/preview-9/caller-pipeline/both-active.png)、[TS2 继续活动](validation/preview-9/caller-pipeline/slot2-still-active.png)、[两者成为上次通话](validation/preview-9/caller-pipeline/both-last.png)。相邻 JSON 是生成该图的实际 HTTP 状态，core-events 文件保存实际核心 DMR 消息与采集器接受结果。没有用直接注入状态的方法替代核心事件。

此项是 Preview 9 发布后的补充验收，使用相同哈希核心，未修改公开镜像和现机。浏览器 DOM、多语言、完整镜像冷启动沿用各自证据；不以本轮 HTTP/软件渲染代替那些检查或实体 OLED/手台验收。

## 复现

使用 [转发测试](rf-whitelist-forwarding-test.md) 所述的固定源码包与核心输出。在已有 `mmdvm-dmr-builder:dev` 基础上，构建含 Pillow 和 DejaVu 字体的隔离测试环境：

```sh
docker build --platform linux/arm64 -t mmdvm-dmr-caller-test:dev \
  -f containers/Dockerfile.caller-test .
docker run --rm --network none --platform linux/arm64 \
  -v "$PWD:/project:ro" \
  -v "/absolute/source-bundle:/sources:ro" \
  -v "/absolute/core-output/dmr:/binaries:ro" \
  -v "/absolute/test-results:/results" \
  mmdvm-dmr-caller-test:dev \
  python3 /project/scripts/test-caller-pipeline.py \
  --source-bundle /sources --binaries /binaries \
  --output /results/caller-pipeline.json
```

`caller-true`、`caller-false` 子目录包含合成身份的核心事件、HTTP 快照和 OLED PNG。最终报告仅在全部断言通过后生成；具体适用的场景才标记相应检查为真，未覆盖的检查不冒充通过。测试结束关闭 HTTP、MQTT 客户端、SQLite 及核心进程。
