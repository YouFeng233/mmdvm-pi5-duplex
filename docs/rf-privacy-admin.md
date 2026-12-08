# 管理员可选射频加密：开发配置

本功能已接入管理页和本机控制器，在隔离环境完成验证，并随[Preview 10 development](preview-10.md)作为默认关闭的实验功能发布；**尚未安装到现机，旧 Preview 9 镜像不含此功能**。仅支持实验核心的 DMRA AES-256 下行及本地重复发射。加密手台上行不提供反向解密，会被拒绝上传到明文 BM 链路。手台型号兼容性和真实板卡时序仍未验收。

## 使用方式

完成电台首次配置并登录 `/settings` 后，使用单独的“可选射频加密（实验）”表单。默认关闭。填入与手台相同的 Key ID 和 64 位十六进制 AES 密钥，再保存。这里的密钥与 BrandMeister 热点密码无关。

留空保留原密钥；Key ID 可单独调整。关闭加密会保留密钥；勾选“明确删除已保存密钥”会同时关闭加密并删除密钥文件。保存成功后输入框清空，读取接口只返回状态和 Key ID，不返回已保存密钥。退出登录会清除尚未提交的密钥输入。

普通电台设置表单与密钥表单分开。修改频率、白名单、语言或 OLED 后，控制器仍按本机加密策略生成 Host 配置，不会因普通设置保存而丢失加密开关或密钥。

旧核心缺少事务保护能力时，界面不允许启用或录入新密钥；后端也会拒绝。已存在策略可以明确关闭，不能静默降级成明文。

## 保存与恢复

密钥只存放在 `/etc/mmdvm-dmr/RFPrivacy.key`，为 41 字节的固定格式：`DMRAES1` 加换行、一个 Key ID 字节、32 字节密钥。文件为 0600，归 Host 的 `mmdvm` 用户所有。策略文件 `Privacy.json` 只保存开关，归 root、0600。密钥不进入 `settings.json`、HTTP 响应、进程参数或错误消息。

保存过程按固定顺序执行：

1. 校验输入、核心能力和现有配置，私下记录原有三个文件及 Host 运行状态。
2. 以 root/0600 持久写入 `.RFPrivacy.pending` 恢复日志，停止 Host 并确认已停止。
3. 原子替换密钥、策略和 Host 配置，同步文件与父目录。
4. 清除并同步恢复日志；原先运行的 Host 才重新启动，原先停止的保持停止。

事务日志含私有原值，必须与密钥一样保密。它不是公开诊断或导出材料。失败时控制器尝试恢复原文件与原运行状态；恢复失败时保留日志，不声称操作成功。若重试时发现并恢复了旧事务，本次提交会停止，要求重新读取配置后再保存，避免旧表单与恢复后的密钥混用。

实验 Host 在每次启动／重载前检查固定恢复标记；标记是普通文件或符号链接时，都在读取配置和打开 modem 前拒绝启动。`--capabilities` 仍可查询，因此控制器能够检查能力和执行恢复。root 控制服务启动时会先恢复未完成事务。损坏或权限异常的恢复日志不会被自动忽略，需要检查恢复状态。

密钥变更会停止／重新启动 Host，清除其旧进程中的密钥。更改 Key ID 不改变 AES 密钥本身；控制器不删除或回退 `/var/lib/mmdvm-dmr/privacy` 的 MI 状态，避免重新使用旧密钥时重置序列。

## 验证与边界

- [应用与事务报告](validation/rf-privacy/privacy-admin-arm64.json)：75 项应用测试，73 项通过，OLED 实际驱动和 NetworkManager 离线解析器两项因容器环境跳过。包括密钥权限、空白保留、删除、错误字段、无能力拒绝、服务停止／启动失败、写入失败回滚、五个文件提交中断点、恢复后重新确认，以及 HTTP 登录／CSRF／跨来源拒绝与响应脱敏。服务动作采用受控 runner，不能当作 systemd 实机验收。
- [真实浏览器报告](validation/rf-privacy/privacy-admin-browser.json)：Windows Chrome 操作 ARM64 临时后端，验证 15 个交互与显示检查；后端加载源码哈希与当前文件一致。测试使用合成身份、公开测试密钥和模拟服务能力，无 modem 或 BM。截图：[桌面](validation/rf-privacy/privacy-admin-en.png)、[800 像素宽](validation/rf-privacy/privacy-admin-800.png)。
- [核心与管理员写入器报告](validation/rf-privacy/host-admin-config-arm64.json)：事务标记为普通文件或悬空符号链接时，都阻止实际 Host 读取配置或打开 modem；管理员真实写入代码生成的密钥与 INI 被实际 Host 接受，TS1/TS2 各 12 个突发解密通过。含原有故障场景共核对 468 个突发。配置写入发生在测试 Host 启动前，服务动作在此使用 dry-run；这不是 systemd 在线改密钥或实体手台通联验收。

新增的出厂检查会拒绝已有密钥、策略、恢复日志和 MI 状态的镜像；目前只检查了构建脚本语法，还未构建含本功能的新镜像。[真实 systemd 联调](rf-privacy-systemd-test.md)现已在 ARM64 虚拟机通过；真实断电、串口 abort 失败、网络已有别名优先级及三款手台互通仍需完成。

## 复现

```sh
docker run --rm --network none --platform linux/arm64 \
  -v "$PWD:/project:ro" -v "/absolute/results:/results" \
  mmdvm-dmr-caller-test:dev python3 /project/scripts/test-privacy-admin.py \
  --output /results/privacy-admin-arm64.json
```

浏览器测试使用 `scripts/test-fixtures/privacy-ui-server.py` 的一次性后端，以 `DMR_PRIVACY_UI_FIXTURE=1` 明确启用，只映射到宿主回环地址。随后运行 `scripts/test-privacy-browser.py --browser /absolute/chrome --output /absolute/results/privacy-admin-browser.json`。后端只使用临时目录、合成账户和模拟服务；测试结束后关闭容器。此夹具不属于生产部署。

后续真实服务测试补上了此前受控 runner 的边界：实际 `mmdvm` 用户、私有文件权限、停启／轮换、启动失败回滚、控制器进程崩溃恢复与 HTTP 503 均通过；这仍不是 Pi 5 实体板卡或物理断电证明。

[Preview 11 development](preview-11.md)继续默认关闭，并修复异常FIFO密钥路径阻塞；新核心20项加载检查与612突发串口回归通过。此前19项真实systemd记录保留旧核心/源码范围，不当作本修复核心重跑的记录。实机及手台互通仍待验证。
