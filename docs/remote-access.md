# 远程管理设置

这些步骤在新树莓派首次创建独立 Web 管理员后执行。Preview 5 的系统账户预设为 `pi-star / raspberry`，可在局域网通过 SSH 进入，无需显示器创建操作系统账户。镜像不包含你的 Tailscale、Cloudflare、DDNS 或远程桌面凭据，也不预先发布外网入口。

## Tailscale

以自己的操作系统管理员登录终端：

```sh
sudo dmr-remote tailscale-login
```

打开终端显示的授权链接，用自己的账户完成绑定，然后运行：

```sh
sudo dmr-remote tailscale-serve
```

工具通过 Tailscale Serve 将本机 8080 服务发布为 tailnet 内的 HTTPS 页面，并将分配给设备的 HTTPS 来源地址加入面板允许列表。不会启用 Tailscale SSH、出口节点或修改设备 DNS。外部访问仍需面板账号密码才能保存配置。

## Cloudflare Tunnel

镜像内置连接器。首次启动后，在局域网打开 DMR Desk，创建并登录面板管理员，再进入「Cloudflare Tunnel」。将为这台树莓派创建的独立 Tunnel 令牌填入密码框，点击保存。绑定后随系统启动。仪表盘按域名直接访问，Web 绑定保持原来的管理来源和 Tailscale 配置。

Cloudflare 控制台中的域名路由需要指向 `http://127.0.0.1:8080`。用浏览器打开该域名，检查 HTTPS 和仪表盘数据。多级子域需要覆盖该主机名的边缘证书。[Cloudflare 通用证书范围](https://developers.cloudflare.com/ssl/edge-certificates/universal-ssl/limitations/)

### 终端配置


在自己的 Cloudflare 账户里创建 remotely-managed Tunnel，把自己的域名对应到 `http://127.0.0.1:8080`。随后在树莓派终端执行：

```sh
sudo dmr-remote cloudflare --origin https://dmr.example.net
```

将示例域名替换为自己的完整 HTTPS 域名，地址不带路径。终端会隐藏输入 Tunnel token；token 不会出现在命令参数或结果输出里。文件保存在 `/etc/cloudflared/token`，由 root 与专用 cloudflared 服务组访问；守护进程以普通系统用户运行。

此命令会添加 Cloudflare 域名并请求启动专用 Tunnel 服务。Tailscale 的已配置入口继续保留。命令成功代表本机设置和服务启动请求已完成；外部账户授权、域名路由和真实连接状态仍需检查。

## 来源地址和状态

```sh
sudo dmr-remote status
sudo dmr-remote origins
sudo dmr-remote origins --add https://another.example.net
sudo dmr-remote origins --remove https://old.example.net
```

允许列表可同时包含 Tailscale 与 Cloudflare 的 HTTPS 地址。移除地址会禁止该来源的管理写入；删除外部 Tunnel 或账户中的路由，需要在对应服务后台操作。

## 远程桌面

镜像包含 Raspberry Pi Connect。先确认 `dmr-screen` 已进入桌面，再以操作系统管理员运行：

```sh
sudo dmr-remote desktop-login
```

按终端显示的链接完成自己账户的绑定。Connect 在屏幕用户的会话中运行，不给该用户 sudo 权限。WayVNC 组件同时保留，但独立 VNC 服务默认关闭；如果要使用独立 VNC，需要先配置认证和私有网络访问。

## DDNS

镜像安装 ddclient，默认不启动。提供商、账户和域名确认后，编辑 `/etc/ddclient.conf`，将凭据文件设为仅管理员可读，并用下列命令启用：

```sh
sudo systemctl enable --now ddclient.service
sudo systemctl status ddclient.service
```

DDNS 更新域名地址，不会自动设置路由器端口转发。Tailscale 和 Cloudflare Tunnel 的设备出站连接可以独立于 DDNS 使用。

## 当前验证范围

ARM64 自动测试覆盖双来源共存、HTTPS 来源校验、token 不出现在命令参数或结果、凭据文件权限，以及配置启动失败时恢复旧配置。实际账户绑定、外网连通和桌面画面仍需在用户自己的账户及树莓派上验证。

官方依据：

- Tailscale Serve：https://tailscale.com/docs/reference/tailscale-cli/serve
- Cloudflare token-file：https://developers.cloudflare.com/tunnel/reference/run-parameters/
- Raspberry Pi Connect：https://www.raspberrypi.com/documentation/services/connect.html
新增[homelab备用Tunnel方案](homelab-cloudflare-backup.md)说明仅connector模式、同Tunnel副本与独立备用域名的区别；[网络升级设计](network-updates.md)明确远程身份与业务配置的保留范围。新增源码能力是否已安装到现机须以部署记录为准，已发布Preview12不自动更新。
