# Preview13 活动Caller的实际Chromium呈现

129项完整流程检查通过并正常关机，其中15项新增浏览器检查。使用已发布Preview13副本及其原有应用、字体、国旗资源，没有覆盖生产应用源码。新增测试在页面中仅替换 `/api/state` 的fetch响应；数据来自[单独通过的ARM64通联夹具](../caller-pipeline-arm64.json)，将一路改为network以同时检查RF与网络配色。没有改后端、身份库或配置，没有连接实际BrandMeister。

新增断言覆盖双时隙活动、ID/姓名/TG/来源、真实SVG加载、灰色卡片、小区域RF绿/网络红、无动画、800×480无页面溢出、历史来源筛选、一路结束后另一路仍活动、中英文标签、电脑面板完整ID/国旗及较粗字体、未知ID保留数字且没有错误国旗。三张截图已逐一视觉检查；显示的“BrandMeister已连接”也是合成状态，不是外网连接证明。

[检查结果](gui-cold-boot-verification.json)与[执行来源](run-provenance.json)。本次未启用签名索引/渠道专项标记，129项不能代替先前的167项完整索引链验证。MQTT、原生核心和白名单链路见前述独立记录；实体七英寸、真实手台和OLED实屏仍待现场验收。测试容器与两个临时卷归档后清理，现场Pi及发布镜像未改动。

以下均为合成身份与合成连接状态：

![英文七英寸活动Caller](active-caller-screen-en.png)

![中文七英寸活动Caller](active-caller-screen-zh.png)

![中文电脑面板活动Caller](active-caller-desktop-zh.png)
