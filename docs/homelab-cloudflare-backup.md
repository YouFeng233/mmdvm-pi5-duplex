# 树莓派作为homelab备用Tunnel入口

当前镜像已安装cloudflared并提供专用低权限服务，默认未绑定账户。main与现机热更新新增仅connector模式：不必给DMR面板添加公网域名，也不因绑定Tunnel重启面板。实际域名、Tunnel、源站地址和账户连接仍待用户提供/确认；不要把Token贴到聊天或仓库。

## 两种拓扑

1. 已有Cloudflare Tunnel：在树莓派运行同一Tunnel的第二个connector。路由配置随Tunnel共享，两台connector都应能访问所有配置源站。副本可同时接收流量，不保证树莓派只在主机故障后才使用。[Cloudflare可用性说明](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-availability/)。
2. 独立备用Tunnel：给树莓派单独的Tunnel和备用域名，用户在主入口不可用时改用备用入口。严格按源站健康切换的需求需另外设计路由/健康检查，不能把connector在线状态等同于源站可用。

同一Tunnel下的`http://localhost:端口`会分别访问每台connector自己。如果服务实际在homelab服务器上，路由源站应使用两台connector均可达的LAN地址。树莓派上有connector不代表服务器断电后其业务仍存在；它提供连接入口冗余。接在同一供电/路由器下，也不能把它宣称为断电或宽带故障的独立灾备。

Tailscale与Tunnel继续独立保留：设备更新时保留两边身份，测试一个入口不能以删除另一个入口为前提。

## 配置方式

仅为其他homelab服务提供connector（现机热更新已支持，未热更新的Preview12工具仍要求origin）：

```sh
sudo dmr-remote cloudflare
```

命令隐藏输入已有Tunnel的token，只保存受限token文件并启动专用Tunnel服务，不添加DMR来源或重启DMR面板；它仍不创建云端域名/源站路由。若同时给DMR面板提供入口：

```sh
sudo dmr-remote cloudflare --origin https://dmr.example.net
```

示例替换为自己的域名；DMR源站使用`http://127.0.0.1:8080`仅适用于该路由总是落在本Pi的场景。多个connector共享路由时，要使用每个connector均可达的实际DMR源站，或为DMR设独立Tunnel。其他homelab应用的身份校验独立配置；给它们加路由不等于给DMR添加管理来源。

Token不进argv或结果，服务使用token-file；Cloudflare内建自动更新不适用于包管理器安装，软件包更新由维护流程处理。[运行参数](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/run-parameters/)。

## 验证

六项ARM64 remote测试通过：双来源保留、凭据不进命令/结果、格式校验、失败回滚，及仅connector模式不更改/重启DMR面板。该证据不等于已连上用户Cloudflare账户。

实际部署后先分别确认两个connector可到源站及外部域名可用，再临时停主connector、检查备用入口、恢复原状态；分别区分connector故障与源站故障。Token只通过设备本地隐藏提示或用户管理的凭据文件提供。域名和服务范围未确定前，不修改现有云端Tunnel路由，也不覆盖已有token。

本轮已在现机通过六项remote专项测试并替换配置模块；测试使用临时目录、dry-run及受控失败，不访问Cloudflare账户。所有业务服务运行实例及业务配置保持不变；仅安装能力，没有填写token、绑定账户、开放域名或改现有路由。已发布Preview12镜像附件保持原样。
