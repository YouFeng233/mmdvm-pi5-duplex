# Preview 12 development 目标与现场验收

开发镜像已公开发布：[下载与版本说明](preview-12.md)。83项镜像内应用、30项出厂、80项完整桌面冷启动检查通过，23项公开附件核对通过。发布源码与已测试镜像的286个应用文件、10个原生文件和两个补丁摘要一致；独立测试夹具与构建提交分别记录，不把后续文档提交当作重新构建镜像。

| 用户目标 | 现有证据 | 待现场验证 |
| --- | --- | --- |
| ARM64 Pi5、DMR双工、软件源更新 | [核心构建](validation/preview-12/core-build.json)、[系统升级](validation/preview-12/upgrade/upgrade-verification.json)：1,665包无待升级/held，Pi5内核6.18.65 | 新镜像重刷后板卡初始化与TS1/TS2双向语音 |
| J-STAR/Pi-Star风格、易读字体 | 灰色主体、蓝色呼号、较粗字体；[800×480渲染](validation/preview-12/preview-12-caller-800x480.png) | 七英寸远距离观看、实体输出 |
| Caller ID、姓名、国家国旗 | 本地资料库/249国旗及[之前实机下行](validation/live-20261207/downlink-and-caller.json)；[本版核心到HTTP/OLED链路](validation/preview-12/caller-pipeline-arm64.json) | 本版真实来话字段及双时隙对应 |
| 无显示器安装、独立Web管理员、BM/频率/资料设置 | [完整冷启动](validation/preview-12/gui-cold-boot-verification.json)含预设SSH账户、Web首次创建、保存、退出、重启清除会话 | 新机实际BM服务器连接及热点密码保存 |
| Wi-Fi与手动地区 | 完整冷启动的有线跳过、手动地区限制；镜像内NetworkManager解析检查 | 用户选择实际地区与SSID后连接 |
| 风扇 | 原有三组持久配置、[实机风扇/温度短测](pi5-performance-20261207.md)；本版出厂启动参数检查 | 新卡下实物风扇与PoE供电 |
| OLED型号/尺寸、IP/TG/Caller/温度、防烧屏微移 | 七配置真实驱动模拟I²C、默认微移及保存检查；[先前实机phase轮换](validation/preview-9/pixel-shift-live-observation.json) | 当前SH1106实屏各字段；其他型号实物 |
| 普通浏览器与开机七英寸Caller | `/dashboard`、`/screen`、Wayland/Chromium自启及崩溃恢复检查 | HDMI/DSI图像、触摸、旋转 |
| 可开关RF ID白名单 | 默认关闭、启用须非空，500基础ID；本版GUI保存与[本版实际核心转发夹具](validation/preview-12/caller-pipeline-arm64.json) | 录入手台允许上行、未录入手台拒绝 |
| 多语言 | 本版冷启动检查简体中文/English、设备默认与浏览器偏好、重启保持 | 文案反馈 |
| 可选下行射频加密 | 默认关闭；[修复核心612突发完整串口回归](validation/rf-privacy/host-keyfix-full-arm64.json)、[20项原生密钥加载](validation/rf-privacy/key-loading-arm64.json)及本版无密钥/实际核心能力检查 | BI7JTA实际发送、三款手台互通、部分写入/持续故障及物理断电；反向解密尚未实现 |
| SSH热测试及可共存远程组件 | 现机此前应用热更新、Tailscale/Cloudflare安装且默认未绑定 | 本版现机测试、用户账户绑定后的远程访问 |

方便时先保持加密与白名单关闭，烧录独立测试卡或按用户计划覆盖安装；系统账户pi-star/raspberry，浏览器首次建立自己的Web管理员。按向导填身份、ESSID、频率、色码和BM密码，确认板卡与网络，再设置TG、分别验证TS1/TS2明文双向。之后单独测试白名单允许/拒绝，核对OLED与Caller字段。

实验加密先不要因界面存在就认为手台已经兼容。待能核对写频软件、算法/Key ID及端到端接收时，再单独测试；加密手台上行当前拒绝上传。大镜像安装可等用户方便时执行，完整镜像未刷入现机；现机已单独热更新通信诊断与Caller状态模块，未替换原生核心。

发布后补充验证：使用本版冻结应用源码与实际发布核心，离线通过12组白名单上行、4组网络下行及MQTT→资料库→HTTP→OLED完整链路。两个二进制与286个应用文件摘要匹配；见[执行来源](validation/preview-12/caller-pipeline-provenance.json)。仅用私有PTY、回环主服务器和合成资料；未进行物理RF/I²C测试，未改发布附件或现机。
