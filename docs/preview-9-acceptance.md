# Preview 9 目标与实物核对

完整镜像已公开发布；[73项冷启动与正常关机](validation/preview-9/gui-cold-boot-verification.json)、[28项出厂检查](validation/preview-9/public-factory-checks.json)、[60项镜像内应用](validation/preview-9/full-image-arm64-tests.txt)及[25项公开附件核验](validation/preview-9/public-release-verification.json)通过。冻结源码2533527，测试副本与生产代码来自同一快照，原始/压缩镜像哈希在release-metadata.json和SHA256SUMS中。

| 用户目标 | 软件或实机证据 | 尚待现场验证 |
| --- | --- | --- |
| 64位Pi5、DMR双工专用 | ARM64 Host e7757d2/Gateway dba831c；其他制式编译关闭，内核6.18.65与模块对应；[核心构建](validation/preview-9/core-build.json) | 完整新镜像重刷 |
| 参考J-STAR/Pi-Star风格 | 灰色主体、蓝色呼号、小状态格、无闪烁；完整面板Noto加粗，屏幕页保留Source Sans Pro/Inconsolata；[界面](preview-9.md) | 七英寸远距离观看 |
| ID、呼号、国家国旗 | 本地联系人/249国旗，真实下行15条映射齐全；[先前实机记录](validation/live-20261207/downlink-and-caller.json)；[真实核心MQTT→身份库→HTTP/OLED](validation/preview-9/caller-pipeline-arm64.json)与双时隙独立结束通过 | 更多实际来话 |
| 独立管理员、BM、频率、联系人 | /settings与四步/setup，认证/CSRF/留空保密/回滚检查；现机BM连接、联系人刷新 | 新镜像重新配置后的实际连接 |
| Wi-Fi与手动地区 | 73项包含手动地区限制/有线跳过，NetworkManager离线解析及回滚 | 用户选实际地区后连接Wi-Fi |
| 风扇 | 三组持久配置，用户确认提速；[短测](pi5-performance-20261207.md)最高51.25°C无欠压/降频 | PoE实物与供电按实际核对 |
| OLED尺寸、多型号、IP/TG/ID/温度 | 七配置及两方向真实驱动/模拟I²C；新独立环境已在现机运行SH1106；方屏有TS2区域 | 其他型号实物、每字段实际排版 |
| OLED轻微换位 | 默认30秒各轴最多1px、Web开关、亮点保留/不裁切/测试图固定；[现机phase变化](validation/preview-9/pixel-shift-live-observation.json) | 用户观察实屏位置效果 |
| SSH小更新 | 285文件校验、现有配置保留、只重启网页/配置/OLED；[热更新](validation/preview-9/hot-update.json) | 大镜像可等用户方便时刷写 |
| 普通浏览器和开机七英寸页 | /dashboard与/screen，真实ARM64 Wayland/Chromium、Guest登录清除及崩溃恢复 | HDMI/DSI实体输出、触摸/旋转 |
| 可开关RF ID白名单 | 默认关闭，启用须非空，最多500基础ID；原生C++500ID与4处RF边界审查；[真实ARM64双工Host/Gateway转发](validation/preview-9/rf-forwarding-arm64.json)：12组上行开关对照、4组下行通过，未录入本机ID也拒绝 | 手台白名单上行放行/拒绝、完整双向语音 |
| 多语言 | 简体中文/English、327文案；设备默认与浏览器偏好、重启保留；新OLED选项与微移文案已翻译 | 用户文案反馈 |

软件检查不替代射频或实屏验收。用户此前确认手台下行可听到和OLED常规信息；新运行环境已发送数据并观测到微移phase变化，不把服务状态当作所有实物已验证。可选RF语音加密是后续独立工作，[离线语音转换和MI持久预留已有原型，尚未接入固件](rf-encryption-research.md)。

用户方便时：保留可用卡作为回退，烧录完整镜像后按向导创建Web管理员、填回DMR身份/ESSID/频率/BM密码与TG；先看板卡和网络状态，再用已录入ID手台短时上行请对端确认，验证未录入ID拒绝。OLED关闭测试图核对IP/温度/TS1/TS2与ID；接七英寸后看自动全屏、重启、触摸四角和旋转。不要把默认关闭的白名单误当作已经启用。
