# Preview 9 开发热更新：字体、OLED 尺寸与防烧屏

应用 `0.1.0-preview.9-dev` 已安装到现机。[Preview 9 完整镜像已公开发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.9)，通过60项镜像内应用、28项出厂与73项完整冷启动检查；25项公开附件大小/SHA256及匿名下载均已核对。旧版Release/tag不变。

## 完整面板字体

`/dashboard` 的正文、姓名/国家、DMR ID、TG、指标与历史表格改用更厚实的 Noto Sans CJK SC / 微软雅黑回退，主体与表格字重600，关键数字700，表格17px；数字使用等宽数字布局。蓝色大呼号与灰色配色保留。`/screen` 的字体和布局不随这次调整变化。浏览器刷新即可加载。

![完整面板新字体，全部为合成通话资料](validation/preview-9/dashboard-font-after.png)

## OLED 的常见物理尺寸与驱动

列表中的英寸是常见模块的对角线尺寸示例，不是 I²C 自动测量结果。相同控制器/分辨率可能装在不同尺寸面板上，按实际模块确认。所有选项针对已经接成 I²C 模式的模块；带 SPI/I²C 双接口的模块也要实际选择正确接口。

| 常见尺寸 | 控制器 | 分辨率 | 说明 |
| --- | --- | --- | --- |
| 0.96 英寸 | SSD1306 | 128×64 | 保留 |
| 0.96 英寸 | SSD1315 | 128×64 | 新增 |
| 0.91 英寸 | SSD1306 | 128×32 | 保留，紧凑排版 |
| 1.3 英寸 | SH1106 | 128×64 | 保留；现机驱动配置继续使用它，未据此认定实物对角线 |
| 2.42 英寸 | SSD1309 | 128×64 | 保留 |
| 1.12 英寸 | SH1107 | 128×128 | 新增，双时隙方屏排版 |
| 1.5 英寸 | SSD1327 | 128×128 | 新增灰度屏驱动，当前信息以黑白显示 |

方屏利用下半屏独立显示TS2，内容包含本机IP、温度、TG/私呼目标、呼号和ID。SSD1327输出转换为驱动要求的图像模式，不把单色帧直接传给灰度驱动。

驱动使用独立 `/opt/dmr-oled-venv`：luma.oled 3.16.0、luma.core 2.6.0。两个纯Python wheel及许可证、固定SHA256和离线安装脚本进入仓库；系统Python包不被替换。未来镜像安装与测试也使用同一运行环境。现机已切换到该运行环境，SH1106仍正常发送显示数据；新型号只完成真实驱动与模拟I²C测试，未宣称所有实物已测。

尺寸资料：[0.96英寸SSD1306](https://www.waveshare.com/wiki/0.96inch_OLED_%28A%29)、[0.96英寸SSD1315](https://www.waveshare.com/wiki/0.96inch_OLED_Module)、[0.91英寸SSD1306](https://www.dfrobot.com/product-2019.html)、[1.3英寸SH1106](https://www.waveshare.com/wiki/1.3inch_OLED_HAT)、[2.42英寸SSD1309](https://www.waveshare.com/wiki/2.42inch_OLED_Module)、[1.12英寸SH1107](https://wiki.seeedstudio.com/Grove-OLED-Display-1.12-SH1107_V3.0/)、[1.5英寸SSD1327](https://www.waveshare.com/1.5inch-OLED-Module.htm)。

## 防烧屏微移

默认开启；Web中可关闭。正常显示每30秒沿小范围移动，各轴最大1像素。移动时清除旧位置，不环绕、不残留；在边缘限制位移，保持亮点与文字完整。测试图固定，便于核对分辨率。反色在位移后处理；建议配合适中亮度使用。微移是降低固定像素长期点亮影响的措施，不代表保证永不老化。

旧配置缺少 `oled_pixel_shift` 时采用默认开启，不改写原有频率、凭据、型号、亮度或测试开关。现机保留 SH1106/I²C-1/0x3C、亮度20、测试图关闭。单独修改小屏设置只重载OLED，不重启收发。

## 验证与实机应用

- [60项ARM64原生检查](validation/preview-9/arm64-tests.txt)，含七种真实驱动、两种方向、微移亮点保留/边缘不裁切/测试图固定，以及配置保存不改变Host.ini。
- [11项真实ARM64 Chromium检查](validation/preview-9/browser-verification.json)，合成双时隙与20条历史；1280/1920/390宽度无页面横向溢出，OLED尺寸、默认微移、开关保存、英文文案通过。
- [285文件热更新核对](validation/preview-9/hot-update.json)，仅重启网页、配置服务和独立OLED；Host/Gateway invocation不变，BM仍连接，板卡打开，现有配置字节保留，设备端保存回滚备份。

[实机32秒观测](validation/preview-9/pixel-shift-live-observation.json)确认OLED持续发送且微移phase变化，两个时点BM均连接、板卡打开，Host/Gateway未重启。OLED服务状态提供周期/范围/phase，便于核对实际运行。完整镜像重刷、手台白名单上行、双向语音和七英寸实体屏仍按[现场步骤](preview-8-acceptance.md)继续验证。可选语音加密仍为独立的未完成开发项。

## 完整镜像候选

冻结源码 `25335275de50443d6ed44a51f2144104264175802a91cb71d12f520c730dd4be`，Host `e7757d2`、Gateway `dba831c`。上游新增Self Only/白名单行为已审查；本项目保持SelfOnly关闭，未录入的本机ID也拒绝，原生500-ID回归通过。修复新增NXDN函数越出条件编译边界的问题，不启用NXDN/P25等其他制式。

[73项完整冷启动与正常关机](validation/preview-9/gui-cold-boot-verification.json)、[60项镜像内应用测试](validation/preview-9/full-image-arm64-tests.txt)、[28项出厂检查](validation/preview-9/public-factory-checks.json)、[系统包复查](validation/preview-9/upgrade-verification.json)、[独立OLED运行环境](validation/preview-9/oled-runtime.json)与[最新核心策略](validation/preview-9/rf-whitelist-native.json)均已保存。系统源最终无待升级/held包，1665个系统包；独立OLED库通过固定wheel离线安装。

完整冷启动实际检查OLED环境和服务路径、默认关闭的出厂OLED、七种型号/英寸标签、默认微移及关闭/开启保存不重启已停止的收发服务、完整面板加粗字体、预设SSH与Web向导、双页面、中英文和浏览器重启恢复。测试专用PTY/设备树/DevTools不会进入发布镜像；尚未进行完整镜像的实际TF卡重刷。
