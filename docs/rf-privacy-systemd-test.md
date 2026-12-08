# 可选射频加密：真实 systemd 联调

本轮在一次性的 ARM64 QEMU 系统中验证生产服务代码，不使用模拟 `systemctl` runner。虚拟机以已发布 Preview 9 的原始镜像为只读来源，复制到独立测试卷，再使用独立 qcow2 写入层。来源 SHA-256 固定为 `ca7d1d2e638b25252e0e01e182384113e7c4f06fd8be39087896b08650a38664`；准备脚本先核对该哈希，拒绝覆盖已有目标。发布镜像未改动，现机未热更新。

## 环境与替代项

- 实际 ARM64 Linux、PID 1 为 systemd、实际 `dmr-dashboard`、`dmr-control`、MMDVM Host 和 Gateway 服务。
- Host 保留 `User=mmdvm`；控制器保留 `ProtectSystem=strict`、`NoNewPrivileges`、受限可写路径及能力集合，未为测试放宽权限。
- 用私有 PTY 代替 UART 板卡，仅为 PTY 缺失的 DTR/RTS ioctl 加测试库；BM 端点是回环 UDP 上完成 Homebrew 认证的本地夹具。没有真实射频或 BM 连接。
- 仅在测试副本加入一次启动失败和密钥替换暂停钩子。生产 Python 代码无这些测试开关。测试通过真实 HTTP 认证／CSRF 和真实控制 socket 操作配置。
- QEMU 模拟 raspi4b，使用匹配的候选 v8 内核；本轮只验证服务，不启动桌面。它不是 Pi 5 硬件、GPU、OLED 或 PoE HAT 验收。

[最终系统报告](validation/rf-privacy/privacy-systemd-arm64.json)通过全部 19 项检查并验证正常关机；[完整串口日志](validation/rf-privacy/privacy-systemd-serial.log)的 SHA-256 保存在报告中。报告也保存基线、实际应用源码、核心和测试夹具的哈希。

## 验证内容

1. 首次配置默认明文，未登录不能读取私有配置。
2. 管理员启用后实际停止／重启 Host；密钥为 0600，归 `mmdvm` 所有，运行进程 UID 与服务用户一致。
3. 两时隙的最终串口帧实际加密并正确解密；更换 AES 密钥后，新密钥可解密、原密钥不能解密。
4. 留空且无改动不重启进程；单独改 Key ID 保留原密钥并重启；普通语言／OLED 设置保存不改密钥、不重启 Host 或 Gateway。
5. 关闭后恢复明文、保留密钥；明确删除后密钥文件消失，MI 日志保留。原先停止的 Host 不因保存密钥而被自动启动；重新录入旧密钥仍延续原 MI 序列。
6. 真正触发一次服务启动失败，确认旧密钥、策略和 Host 配置恢复，旧密钥下的通话继续正常。
7. 在实际密钥文件重命名后、事务提交前暂停控制器，确认恢复标记和部分更新均存在。手动尝试启动 Host 时，进程退出码和日志证明启动保护生效，且没有串口初始化。
8. 对控制器主进程发送 `SIGKILL`，验证 systemd 自动重启控制器、恢复原文件与原先运行的 Host，随后使用原密钥的通话正常，MI 未重复。不是物理断电测试。
9. 密钥操作没有重启 Gateway；服务日志与 HTTP 响应不包含测试密钥。

`Type=simple` 的 start job 成功不代表 Host 已完成初始化。测试等待 HTTP 健康接口后才发送请求；启动保护检查也核对进程退出状态、日志和串口活动，而不只看 `systemctl start` 返回码。

## 联调发现的修复

控制器进程被杀后，本地 RPC 可能读到空或截断回复。原客户端把它交给 JSON 解析器，导致网页按参数错误返回 HTTP 400。现在将缺失、截断、无效或非对象回复归为连接／服务错误；网页返回 HTTP 503“配置服务不可用”，不会把它当作用户密钥填写错误。合法的服务端字段校验回复仍保留。

[RPC 与应用回归](validation/rf-privacy/privacy-rpc-arm64.json)包含 77 项检查，75 项通过、2 项环境跳过；新增关闭／截断／畸形回复及合法字段错误检查。真实进程中断场景也单独核对 HTTP 503。

## 复现

先用 `scripts/build-privacy-systemd-fixtures.py` 在断网 ARM64 容器构建帧编码／检查工具及测试库，然后用 `scripts/prepare-privacy-systemd-image.sh` 准备独立副本。输入分别挂到 `/image`（只读原始镜像）、`/project`（源码）、`/binaries`（实验核心）、`/fixtures`（测试工具），输出为 `/output`。

用已有 `scripts/qemu-boot-test.sh` 启动该副本，QEMU 与容器都不配置网络，结果写到独立 `/results` 卷。脚本会完成测试并正常关机；用 `scripts/collect-privacy-systemd-test.py` 从串口日志提取结果，同时要求记录通过、QEMU 正常退出、出现内核关机日志且无 kernel panic。不能仅凭模拟器退出码判定成功。

本轮没有制作或发布包含此功能的新正式镜像。真实 Pi 5 停止时序、实际断电、手台互通和完整新镜像验收仍待完成。
