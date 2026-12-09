# 可选 Netdata 监控（开发中）

本功能属于后续开发源码，已发布的v0.1.0镜像和v0.1.1应用包均未包含Netdata网关；本开发不会改写其签名附件。本地v3前端的图表时间边界与子目录字体资源仍需完善，尚不宣称图形界面验收完成。

新版网页包含认证的 `/monitor/` 入口，使用原Web管理员会话，默认直达本地v3仪表盘。每次请求验证会话，不向Netdata转发DMR Cookie或Authorization；只代理GET到固定回环目标。缺少监控服务时显示不可用，不影响DMR面板。只读sysfs插件采集CPU温度及风扇，不使用串口，不触发发射。

可选组件安装命令为 `sudo sh scripts/install-netdata.sh`，前提是应用已经包含认证监控网关。离线镜像构建可显式设置 `DMR_INSTALL_NETDATA=1`，默认不增加组件。使用官方稳定Debian13 ARM64源，固定公钥指纹 `6E155DC153906B73765A74A99DD4A74CECFA8F4F`，由APT验签；安装器拒绝删包和升级无关既有包。旧固定更新器未登记该源时将源配置留为禁用文件，避免阻断系统维护。

默认5秒采样，RAM模式短期历史，不长期写入历史数据库；服务重启后内存历史清空。配置关闭Cloud、匿名统计、StatsD和不需要的采集器；Cloud运行开关位于数据目录cloud.d/cloud.conf，验收时同时检查实际配置值、ACLK未连接、未认领、没有连接次数及下次重连计划。v2.13.0的`/api/v1/info`将`cloud-enabled`固定输出为true，不能用这个字段判断开关是否生效；参见[该版本源码](https://github.com/netdata/netdata/blob/v2.13.0/src/web/api/v1/api_v1_info.c#L123)。只监听回环地址，CPU限额为半个核心。内存软/硬限额仅在内核内存控制器启用时生效；不能以配置值代替实际测量，也不会自动改启动参数或重启主机。

验证包括稳定源、会话、HTTP代理、凭据隔离及错误处理。实际浏览器出现无图表时，先核对可信UTC、浏览器时间、采集器时间和API查询边界，不猜测或伪造时钟。对于前端CSS生成的根路径字体请求，网关仅接收严格的十六进制哈希woff/woff2文件名，保持原管理员会话验证和固定回环目标，字体仅映射至Netdata自己的`/v3/`目录；不会开放任意根路径代理。该兼容分支与HTTP/认证/更新边界共37项ARM64检查已通过，真实Netdata字体渲染仍需浏览器验收。现场地址、服务实例、占用和截图等验证记录仅保存在本机，不推送公开仓库。

参考：[官方原生安装](https://learn.netdata.cloud/docs/netdata-agent/installation/linux/native-linux-distribution-packages)、[数据库配置](https://learn.netdata.cloud/docs/netdata-agent/configuration/database)。

发布源码归档中的自定义`.plugin`必须使用LF换行，已用Git属性固定；不能仅检查Windows工作区文件或Git blob，必须读取实际`git archive`输出验证shebang。
