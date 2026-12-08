# 开发镜像构建与复现

此流程仅操作 Docker 容器和工作区中的镜像文件，不操作物理 TF 卡。脚本固定输入输出路径，并拒绝覆盖已有开发镜像。正式使用前还需 Pi 5 实机验收。

1. 下载官方 `2026-12-02-raspios-trixie-arm64.img.xz`，核对 SHA-256：`8a224ffdf4c755418d74419a0e5a3a73e3017f546e4d8af1b95a0696fdb240b5`，解压到独立的 base-images 目录。
2. 在项目目录运行 `docker build --platform linux/arm64 -f containers/Dockerfile.build -t mmdvm-dmr-builder:dev .`。构建从 `upstream.lock.json` 指定的上游提交取源码，应用 DMR 专用补丁。
3. 从该容器 `/artifacts/dmr/` 提取二进制到项目 `build/arm64/`，运行 `scripts/arm64-smoke.py` 和 `dashboard/tests`。
4. 构建 `containers/Dockerfile.image`，得到 amd64 的镜像操作 / QEMU 工具。只在隔离容器内使用 privileged，以映射工作区镜像文件的 loop 设备。
5. 为 `scripts/prepare-image.sh` 提供三个挂载：只读 `/images`（官方解压文件）、只读 `/project`（本项目）、可写且空的 `/output`。它创建 12 GiB 的 `dmr-pi5-dev.img`，扩展第二分区和 ext4，然后在 ARM64 chroot 内通过稳定软件源升级和安装。
6. 在 Linux 环境运行 `python3 -m dmr_dashboard.update_ids --directory build/ids`，获得经过验证的个人设备资料库。批量数据不包含在源码压缩包中。
7. 准备 `/sources` 只读目录：两个固定提交的上游源码 tar.gz、`host-dmr-only.patch`、`build-dmr.py` 和 `upstream.lock.json`。运行 `scripts/finalize-image.sh`，挂载同样的 `/project` 和 `/output`。该步骤加入资料库、对应源码，并在实际 ARM64 文件系统中运行测试、检查 systemd 单元、清除共享机器标识并检查出厂状态。
8. QEMU 测试在独立 qcow2 覆盖层运行，基础镜像只读。`scripts/qemu-boot-test.sh` 目前使用 raspi4b 兼容性模型，不能验证 Pi 5、HAT、真实射频、屏幕和 PoE。测试结果必须单独记录，不能将启动尝试视为通过。
9. 全部文件操作结束后再压缩并生成 SHA-256。压缩或 QEMU 读取期间不能修改基础镜像。

## 初始使用设计

当前版本按用户要求预设系统账户 `pi-star / raspberry`，SSH 仅接受可信局域网 / Tailscale 等私有来源，首次启动生成每台机器独立的主机密钥。不会弹出系统账户创建向导。屏幕使用锁定密码、没有 sudo 权限的 `dmr-screen` 用户自动登录 Wayland 桌面并打开 `/screen`。

`/screen` 为只读 Caller 页面，未创建 Web 管理员时也保持显示。普通浏览器第一次访问面板会跳到 `/setup` 创建独立 Web 管理员，后续从 `/settings` 登录修改。身份、射频与网络参数填写前，DMR 服务保持未配置。

可信局域网同源 HTTP 支持首次引导、登录和配置，包含会话与 CSRF 校验；远程入口使用显式配置的 HTTPS 域名。

Tailscale 和 cloudflared 独立安装，允许同时运行。管理 HTTPS 域名填写到 `/etc/dmr-dashboard/environment` 的 `DMR_PUBLIC_ORIGINS`，用逗号分隔，随后重启 `dmr-dashboard`。入口必须代理到本机 8080 端口，并传递 HTTPS 的 `X-Forwarded-Proto`；请求仍须登录和 CSRF 校验。Tailscale 使用 Serve，Cloudflare 使用已绑定自己账户和域名的 Tunnel。DDNS 的 ddclient、远程桌面的 Connect/WayVNC 也需要先配置自己的账户与认证。具体远程配置与真实连通验证仍在进行。

## 已记录版本

第一份开发镜像：Pi 5 内核 6.18.65，Chromium 156.0.8078.114，Tailscale 1.104.7，cloudflared 2026.11.2，Raspberry Pi Connect 2.16.0，WayVNC 0.10.2。精确发行版本以镜像 `packages.tsv` 为准。
## 公开预览镜像

使用 `containers/Dockerfile.publish` 构建工具，然后为 `scripts/prepare-public-image.sh` 挂载只读 `/candidate`（已完成 finalizer 的镜像）和空的可写 `/output`。脚本复制为独立镜像，检查出厂状态，删除身份库全部内容，并在卸载后运行 e2fsck、zerofree 和只读文件系统检查。这样公开文件中不携带完整 RadioID 用户目录，也不残留被删除的数据块。原始候选镜像不修改。

对这份公开镜像重新运行 QEMU 服务启动自检；随后 `xz --keep --threads=4 -3 --check=sha256`，执行 `xz --test` 并为压缩文件和原始镜像生成 SHA-256。QEMU 仍使用只读基盘和独立覆盖层。

## Preview 3 增量构建

`scripts/revise-public-image.sh` 仅从 `identity_seed=false` 且无管理员、设置、测试标记的公开出厂镜像复制到空输出目录。挂载只读 `/image`（公开 Preview 2 的原始镜像目录）、只读 `/project`、空的可写 `/output`，使用 `containers/Dockerfile.publish` 工具容器。它更新应用和 kiosk，禁用未使用 RPC/NFS，运行实际 ARM64 文件系统内测试及 13 项出厂检查。不会从个人候选镜像携带用户目录。

GUI 自测先由 `prepare-gui-test-image.sh` 生成一次性副本，再用 QEMU 和独立 qcow2 覆盖层运行。其测试专用 Chromium 参数、watchdog override、调试 shell 和账户夹具不得进入发布镜像。测试 DTB 必须保留 PM 节点，配合测试专用 watchdog=0；生产官方配置不修改。

`.github/workflows/assemble-preview-3.yml` 手动执行。它校验已发布 Preview 2、极小差分及重建后的原始/压缩 SHA-256，再上传到已有草稿，不会自动发布。重建输出流经 SHA-256 和 xz，避免同时保留两份原始镜像。压缩文件必须与本机已经测试的候选逐字节相同；否则任务失败。

## Preview 5 无显示器版本

使用公开 Preview 3 作为只读 `/image/dmr-pi5-dev.img`，以当前源码只读挂载 `/project`，向空的 `/output` 运行 `scripts/revise-public-image.sh`。它复制新的应用与部署文件，在 ARM64 chroot 中运行 `dmr-headless-setup`，创建用户要求的系统账户、配置局域网 SSH 与独立 Web 首次引导，再运行应用测试和 18 项出厂检查。每台设备的 SSH 主机密钥由首启服务生成，公开镜像不携带共享私钥。

完整从官方镜像构建时，`install-rootfs.sh` 与 `finalize-image.sh` 也使用同一 headless 安装脚本。GUI 测试识别此版本标记，直接验证生产预设账户和 SSH，不再替换 UID 1000 的账户向导。QEMU 仍采用一次性副本、无 GPU Wayland 与无外部网络模型；这些测试参数不进入发布镜像。

## Preview 6 系统全量升级

从出厂状态的公开 Preview 5 原始镜像创建新文件，以 `DMR_UPGRADE_PACKAGES=1` 运行 `scripts/revise-public-image.sh`。这会同时映射候选的根分区和 FAT 启动分区，在 ARM64 chroot 中执行 `upgrade-rootfs.sh`，要求所有软件源刷新成功，再执行 `apt-get full-upgrade`，检查无剩余升级、无 held 包、依赖与 dpkg 审计干净。构建中禁止启动服务，完成后清除可能由包安装生成的 SSH 主机密钥与机器标识。

`finalize-upgrade-evidence.sh` 将内核版本与升级证据保存到镜像和输出目录，并检查 ext4。`extract-qemu-kernel.sh` 只读提取候选启动分区的 kernel8 / initramfs8，为模拟器创建独立测试 DTB；生产 DTB 不修改。完整 GUI 自测增加运行内核、模块、DMR 核心与更新后的远程工具检查。精确升级清单和策略以本次构建附件为准。

## Preview 7 外设与核心构建

完整构建、finalizer 和公开旧镜像 revision 统一运行 `install-appliance-features.sh`。仅离线 ARM64 factory image、已挂载候选 FAT 启动分区且没有用户配置 / Web 管理员时允许执行。它安装 OLED、I²C、Wi-Fi / ping 依赖，创建 OLED 服务用户和 I²C 组，安装新增 systemd 单元，启用默认散热 / I²C 启动配置。不在构建容器中操作实际风扇或无线接口。

`install-core.py` 在替换二进制前核对上游锁、当前补丁摘要、ELF64 AArch64 架构和两个二进制 SHA-256，任何一个不一致都会在替换之前失败。revision 现在必须提供本次构建的 `build/arm64`，会把 Host / Gateway 和构建清单一起更新；不能仅更新网页后继续携带旧 Host。

revision 无论是否全量升级都会挂载自己的启动分区。启用 `DMR_UPGRADE_PACKAGES=1` 时，在补齐外设依赖之后执行稳定软件源全量升级并生成完整证据。用户账户、Wi-Fi profile、OLED / 风扇 / 无线地区保存值、射频 INI 和 Web 数据库均不允许作为公开 factory input。

GUI 冷启动检查分别验证：未创建管理员时 `/screen` 保持 Caller、普通浏览器跳 `/setup`、独立设置页创建账户 / 登录 / 保存参数 / 退出、Guest 浏览器崩溃重启后清除会话。测试仅在独立副本 / overlay 上执行，不将 QEMU 参数写入发布镜像。

Preview 7 的 revision 还需将对应源码包只读挂载为 `/sources`：两个固定提交 tar.gz、当前 `upstream.lock.json`、`host-dmr-only.patch`、`build-dmr.py` 与含逐文件 SHA-256 的 `source-manifest.json`。`verify-source-bundle.py` 核对它们与当前构建一致，随后放入镜像的 `/usr/share/doc/mmdvm-dmr/source`。


## 下一版实验核心的镜像接入

`revise-public-image.sh` 和 `finalize-image.sh` 增加显式构建选项 `DMR_EXPERIMENTAL_RF_PRIVACY=1`。这只选择带实验功能的核心，不会创建密钥或启用无线加密。默认构建仍要求普通核心；含实验元数据的核心不能被普通安装流程默默接受。不要用这个选项修改已发布 Preview 9 或现场系统。

先从已校验的普通源码目录创建新的对应源码目录（输出目录必须不存在）：

```sh
python3 scripts/prepare-source-bundle.py \
  --upstream-bundle /verified-baseline-sources --project . \
  --output /new-experimental-sources --experimental-rf-privacy
```

新目录包含原上游源码、基础补丁与构建脚本，以及保持项目相对路径的实验补丁、原生 C++ 源码、AMBE FEC 源码、第三方许可证/作者/来源记录和实验构建脚本。`source-manifest.json` 明确标记实验模式；所有摘要及对应项目文件都必须匹配，重新计算被改动文件的摘要也不能绕过与当前源码的比较。

把新目录只读挂载为 `/sources`，把匹配的 ARM64 构建产物放入候选项目的 `build/arm64`，再对只读 factory base 创建独立输出。镜像安装前，`install-core.py --privacy-project /usr/share/doc/mmdvm-dmr/source` 同时核对实验补丁、固定的十个原生源码文件、实验标记、事务恢复保护能力以及原有的上游锁、基础补丁、ELF 架构和二进制摘要。任何校验失败都会在替换核心之前停止。随后在 ARM64 chroot 内执行已安装核心的 `--capabilities`，确认动态库可用且输出与构建清单一致。

此接入尚不是下一版镜像的发布证明；仍须完成新候选的出厂检查、系统升级证据、应用测试和完整冷启动检查。实物手台加密互通与物理断电恢复仍待现场验证。

已完成[独立 ARM64 核心安装验证](validation/rf-privacy/image-core-integration.json)：24 个对应源码文件匹配，两个已安装程序实际运行、能力报告与清单一致，14 项安装/源码包回归检查全部通过。该记录只覆盖核心交付接入，不代表完整 Preview 10 镜像已经通过测试或发布。

旧 factory base 中的普通 `dmr-boot-selftest` 只在与仓库历史启动验证脚本逐字节一致时，才允许从新候选副本移除；未知内容或测试夹具标记仍直接拒绝。候选出厂检查要求该脚本、测试钩子及所有加密密钥/状态均不存在。


实验 Host 的编译可使用仓库提供的 `containers/Dockerfile.rf-privacy-test`（在 ARM64 基础编译容器上增加 OpenSSL 开发库）：

```sh
docker build --platform linux/arm64 -f containers/Dockerfile.build -t mmdvm-dmr-builder:dev .
docker build --platform linux/arm64 -f containers/Dockerfile.rf-privacy-test -t mmdvm-rf-privacy-test:dev .
# 先将基础编译容器 /artifacts/dmr 提取至独立 baseline-binaries 目录。
# /sources 为发布附件 MMDVM-DMR-upstream-source.zip 解压目录；/privacy-output 必须为独立输出目录。
docker run --rm --platform linux/arm64 --network none \
  --mount type=bind,src=/absolute/project,dst=/project,readonly \
  --mount type=bind,src=/absolute/sources,dst=/sources,readonly \
  --mount type=bind,src=/absolute/baseline-binaries,dst=/baseline,readonly \
  --mount type=bind,src=/absolute/privacy-output,dst=/privacy-output \
  mmdvm-rf-privacy-test:dev python3 /project/scripts/build-privacy-host.py \
  --source-bundle /sources --gateway-binaries /baseline --output /privacy-output
```

将 `/privacy-output` 的核心产物放入专用候选项目的 `build/arm64`，再按上面的显式实验镜像流程安装。实际生产内容以 `image_build_source_commit` 为准；Release 源码提交同时包含后续的验证记录、冷启动测试和发布工作流，发布前须逐文件确认应用与原生源码仍匹配已测试镜像。不要将测试镜像、测试账户、调试 drop-in 或密钥目录当成出厂输入。

## Preview13：签名应用与镜像内容一致

公开镜像 revision 构建现在必须额外只读挂载 `/application-release/application.zip`。签名包使用镜像已安装的公开信任密钥验证，其序号必须恰好等于 bootstrap 的最低序号；构建脚本不会从包内导入密钥，也不会降低最低序号。

`install-factory-application.py` 仅接受显式离线根目录、`DMR_IMAGE_BUILD=1`、root 身份以及 `identity_seed=false` 的无配置工厂镜像；拒绝 `/`、管理员数据库、射频设置、更新历史、待恢复事务及备份。它先核对完整源文件集合与签名内容。明确列出的 UTF-8 文本类型仅允许 CRLF/LF 差异，其他内容逐字节比较；真正安装时始终使用签名包原始字节，整体替换应用目录以移除旧模块，并从这些字节重新冻结独立更新器。

应用测试前安装一次，测试后再只读核对签名内容、文件集合、出厂记录与独立更新器。结果写入 `application-release-verification.json` 及镜像 manifest 的 `application_release`；它描述出厂基线，后续应用更新以更新器事务状态为准。离线构建失败必须丢弃新候选，不能把这个构建工具用于已配置设备。个人开发镜像的 finalize 路径不代表完成此公开镜像验证。

[ARM64 回归记录](validation/factory-application-arm64.json)覆盖这一步的临时签名夹具及整个应用测试集；不替代实际新镜像的冷启动验收。

工厂镜像中的 `/opt/dmr-install/scripts` 携带当前完整构建脚本目录，供镜像内同一测试集检查 shell 入口及独立更新演练源码；这些源码不会安装为测试服务或首启钩子。实际候选测试曾捕获旧的部分复制流程缺少 `prepare-image.sh` 与 `application-update-selftest.py`，构建因此拒绝发布。

## 内核提取工具环境

`extract-qemu-kernel.sh` 需要 `fdtput`。在现有镜像操作容器基础上运行 `docker build -f containers/Dockerfile.kernel-extract -t mmdvm-image-tools:kernel-extract .`，使用该工具镜像只读挂载候选与项目、单独挂载可写 `/kernel` 后执行提取脚本。设备树工具只进入构建工具容器，不为模拟器修改生产设备树；测试DTB仍位于独立目录。
