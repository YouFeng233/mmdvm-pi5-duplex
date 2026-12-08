# 非正规密钥路径：管道阻塞修复

状态：修复已收录[Preview 11 development](preview-11.md)并公开发布；20项加载检查、612突发串口回归和新镜像77/30/80项检查通过，现机尚未更新。已发布 Preview 10 development 附件不变；它的正常 Web 密钥写入使用原子替换的正规文件，不创建管道。

## 问题与修改

启用实验加密并把密钥路径手工设为无写入端 FIFO 时，原加载器先用阻塞方式打开路径，随后才检查文件类型，因而停在 open，无法及时拒绝该配置。对与发布版对应的原生源码复现：有效密钥和关闭模式及时返回，而启用模式的 FIFO 等待2秒仍未返回，测试终止该子进程。

修复只为只读打开增加 `O_NONBLOCK`，然后仍执行原有正规文件、当前用户所有、0600、单链接、41字节和格式检查。异常路径仍保持“要求加密但密钥不可用”，不会自动关闭加密并放行明文。密钥缓存与持久MI算法没有改动。

## 验证

[原生加载器对照](validation/rf-privacy/key-loading-arm64.json)复现发布版源码的阻塞，并对修复源码通过20个检查：有效密钥、无写入端/有写入端FIFO、关闭模式、目录、缺失/相对路径、软链接、硬链接、错误长度/格式/权限/所有者及Unix套接字。相对路径负例运行目录内实际存在有效密钥，避免把文件不存在误当成通过。有效→无效→有效→关闭的同进程重配置也通过。测试使用真实QueueCipher配置接口；未使用的语音代码由链接器丢弃，不能把这个专项当作完整Host验证。

[完整ARM64 Host/Gateway串口回归](validation/rf-privacy/host-keyfix-full-arm64.json)另行通过，实际二进制和源码摘要均记录在报告：

- 默认关闭及明确关闭时，输出的276个串口帧与原核心逐字节相同。
- 正常加密、迟入/缺帧、双时隙并发、MI重启、网络/RF拥塞、看门狗/超时、生成别名、管理员写入配置及四组abort EIO恢复均通过，共612个最终语音突发正确解密。
- 六种无效配置包括FIFO；不仅要求没有RF语音，还要求Host实际处理来话并记录密钥/持久预留拒绝，避免把进程卡住当成静默拒绝。[日志片段](validation/rf-privacy/key-fifo-host-log-excerpts.json)同时确认协议处理器启动和FIFO配置下的主动拒绝。

本轮不涉及真实UART、RF或BrandMeister，不能替代手台互通、真实硬件中止时序或物理断电验收。公开Preview10核心为90b8f6a…，独立修复核心为878498f8…；不要混淆两个版本的证据。

## 重现

```sh
python3 -B /project/scripts/test-privacy-key-loading.py   --source-bundle /sources --baseline-project /preview10-source   --output /results/key-loading-arm64.json
```

在ARM64、root、`--network none`的独立容器中运行，挂载固定上游源码、发布版源码与当前项目；结果路径必须不存在。完整Host回归另运行 `test-privacy-host.py`，使用新核心、基础二进制和独立结果目录，不加专项选择参数。测试资料只使用公开丢弃密钥。
