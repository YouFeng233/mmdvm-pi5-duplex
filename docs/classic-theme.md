# 稳定灰色 Caller 界面

按用户原有 Pi-Star 页面的设计语言调整：深灰背景、灰色内容区、深灰表头、蓝色大呼号，交替灰色历史表格。保留 `/screen` 与 `/dashboard` 两种尺寸布局，数据、管理员和认证共用。

来话时主体背景和呼号颜色保持不变，仅状态与时长小格提示：网络下行为红色，本地 RF 接收为绿色；结束后恢复普通底色，保留上次呼号。显式禁用动画和过渡，不采用整卡换色或闪烁。

呼号和数字使用本地附带的 Inconsolata；中文使用系统无衬线字体。字体来自 [Google Fonts 官方仓库](https://github.com/google/fonts/tree/main/ofl/inconsolata)，SIL OFL 许可证随字体一同包含，不依赖外网字体服务。

[浏览器观察记录](validation/classic-theme/browser-observation.json) 不包含原设备的真实通话人资料。原设备仅进行只读观察，没有修改设置、重启或发射。

之前的大色块 Preview 4 保持内部草稿，未公开发布；按新设计构建的下一份预览镜像验证进行中。Preview 3 下载仍保持原样。
