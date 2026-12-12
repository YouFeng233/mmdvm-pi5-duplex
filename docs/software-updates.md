# Web 软件更新与系统维护

截至 2026-12-12，正式 Latest 为 [v0.1.1](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.1)（应用序号 4），开发渠道为 [v0.1.2-dev.10](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.2-dev.10)（应用序号 13）。新镜像默认 Stable。现役 Pi 5 安装 dev.10，订阅仍为 Stable，冻结更新器为 dev.5、独立序号 2。订阅只决定在线查询的渠道，低序号包不会覆盖已安装的高序号包。[开发交接及索引有效期](CODEX_HANDOFF.md) · [现役操作与回退](recording-operations.md)

应用包要求更新协议 2。录音安装器还会检查运行时完整性、录音维护和系统维护接口。新卡从 v0.1.0 到现役完整功能的步骤仍待独立核验，请勿仅凭应用版本推断所有可选组件已经安装。

## 使用方式

管理员打开`/settings/updates`，查看硬件型号/修订、架构、操作系统、基础镜像、运行内核和当前MMDVM固件证据。没有记录的版本显示未知，不用应用版本冒充镜像或板卡版本。

- 在线：从预置HTTPS签名索引检查并下载软件包，校验后选择安装。
- 本地：选择本项目发布的签名ZIP（最大64MiB），分块上传；完成后先验签、检查机型/架构/系统大版本并暂存，再选择安装。上传本身不启停业务。IMG/XZ整卡镜像不在此刷写。
- 包可包含网页、控制、OLED等程序，以及MMDVMHost/DMRGateway配套核心。包含核心时先在页内确认短暂停止收发；安装前以mmdvm用户检查版本/依赖，已启用加密时检查能力不降级，启动后核对服务实例稳定，再提交。配置、管理员及各服务原有启停状态保留；失败恢复旧程序。MCU板载固件不自动刷写。
- 系统维护：先刷新并展示当前Debian大版本稳定源的包计划，点击后锁定版本执行。拒绝其他发行版/未登记源、删包计划和已损坏的包管理基线；下载后再核对状态。使用APT签名信任，备份并保留配置，不提供系统包整机回退。需要重启时显示独立按钮，不自动重启。
- 发生包配置失败或安装进程中断，显示需要继续处理；复用原计划尝试完成配置。Debian 13 → 14等大版本使用全新刷卡。

## 平台门禁

签名包携带设备树compatible、ARM64架构、系统ID与大版本，并在暂存和安装前分别核对。当前发布目标仍为Pi5/Debian13；Pi4及香蕉Pi需要各自验证的目标和驱动/镜像，当前包不会宣称通用。旧签名应用包只按其原有Pi5/Debian13范围处理。

新包要求更新器协议2；旧Preview13/14独立运行时不能安装新协议包，需要先换到带新运行时的基础镜像。GitHub Latest用于找到最新正式发布，设备仍使用固定公钥验签和单调发布序号，不以Latest字符串作为安装授权。

## 只读核对渠道索引

在仓库根目录使用安装了 Python 3 和 OpenSSL 3 的 Linux 环境执行。命令只读取当前检出的公钥和索引，调用项目验签代码，输出渠道、版本、应用序号和 UTC 到期时间。核对设备或线上行为时，还需确认实际获取的索引与本地文件摘要一致。

```sh
PYTHONPATH=dashboard python3 -B - <<'PY'
from datetime import datetime, timezone
from pathlib import Path
from dmr_dashboard.release_index import verify_index

key = Path("deploy/update-trust/release-ed25519.der").read_bytes()
for channel in ("stable", "preview"):
    signed = Path(f"updates/{channel}.json").read_bytes()
    try:
        entry = verify_index(signed, key, channel)
    except ValueError as error:
        print(channel, error)
        continue
    until = datetime.fromtimestamp(entry["expires_at"], timezone.utc)
    print(channel, entry["version"], entry["sequence"], until.isoformat())
PY
```

校验失败先检查时间、仓库版本、签名和对应渠道。索引有效期只影响在线查询。应用安装仍由更新器独立核对签名、平台和序号。

## v0.1.0 镜像阶段的验证范围

已完成226项成品镜像内ARM64应用检查（无跳过）、35项出厂检查、实际Edge合成后台交互检查，以及使用临时签名本地仓库的真实ARM64 APT/dpkg安装、失败和继续配置实验。后续官方Debian公钥文件名兼容与大版本门禁4项ARM64专项通过，现机稳定源只读核对通过，未执行APT。APT测试包只是测试数据，不是真实内核；设备树身份和仓库策略仅在测试容器内模拟，生产代码不允许自定义源。两张中英文截图已视觉检查并修正翻译与确认框尺寸，最终截图复验完成。完整镜像压缩与完整解压摘要一致，191项冷启动/更新链与正常关机已通过；实体射频验收尚未完成，不把单元测试等同实物升级成功。
