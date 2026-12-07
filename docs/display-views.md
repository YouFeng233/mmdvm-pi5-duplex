# 按用途选择显示页面

两个入口共用通话数据、最近 20 次历史、Web 管理员及配置 API：

| 地址 | 用途 |
| --- | --- |
| `/screen` | 七英寸桌面屏，大字呼号、姓名、国家、TG 与双时隙，历史表格单独滚动 |
| `/dashboard` | 普通浏览器面板，含系统状态 |
| `/` | 普通面板的兼容入口 |
| `/settings` | 独立管理页，需要登录 |
| `/setup` | 首次四步配置向导，包含手动网络地区 |

两种页面均采用用户现有 Pi-Star 的灰色内容、深灰表头、蓝色呼号；仅状态和时长小格在通话中显示红色或绿色，不采用整卡换色、闪烁或动画。Source Sans Pro 与 Inconsolata 字体内置，中文使用系统中文字体。参见 [经典主题](classic-theme.md)。顶部可互相切换，桌面开机默认打开本机 `/screen`。

Preview 5 起，局域网浏览器首次访问会引导创建独立 Web 管理员；设置需要登录与 CSRF 验证，Caller 主页免登录。预设 SSH 系统账户与 Web 账户独立。局域网写入要求可信本机代理提供真实私有来源，并校验同源；外部 HTTPS 入口仍须显式配置。

灰色主题已完成 800×480、1024×600 及普通面板 1280×720 浏览器观察，整页无溢出；800×480 / 1024×600 呼号分别为 64px / 76px。[观察记录](validation/classic-theme/browser-observation.json) 不含原设备真实通联者资料。旧版 30 / 31 项 GUI 记录只对应原候选，不能代替新增无显示器功能的整镜像验证。

[Preview 7 已发布](https://github.com/YouFeng233/mmdvm-pi5-duplex/releases/tag/v0.1.0-preview.7)。完整镜像通过 [53 项冷启动检查](validation/preview-7/gui-cold-boot-verification.json)，包括预设系统账户、SSH、桌面自动打开 `/screen` 和四步 Web 向导。未创建 Web 管理员时，屏幕页保持 Caller，普通浏览器访问面板进入 `/setup`；保存后在 `/settings` 管理。实体 HDMI / DSI 显示与触摸效果仍需实机确认。更早 Release 和 tag 保持原样。
