"""Local administrator setup for optional remote services; no token in argv."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from .control import write_atomic
from .maintenance import serialized_configuration


def origin(value):
    if not isinstance(value,str) or any(c.isspace() for c in value):
        raise ValueError('HTTPS 地址格式错误')
    parsed=urlsplit(value)
    if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        raise ValueError('只接受完整 HTTPS 来源地址，例如 https://dmr.example.net；不带路径')
    try:
        port=parsed.port
    except ValueError:
        raise ValueError('HTTPS 端口无效') from None
    if not re.fullmatch(r'[A-Za-z0-9.-]+',parsed.hostname) or port is not None and not 1<=port<=65535:
        raise ValueError('HTTPS 主机名无效')
    return 'https://'+parsed.hostname.lower()+(':'+str(port) if port not in (None,443) else '')

class RemoteConfig:
    configuration_lock_schema = 1
    update_write_guard_schema = 1
    @property
    def maintenance_root(self):
        return self.root

    def __init__(self,root=Path('/'),dry_run=False):
        self.root=Path(root)
        self.dry_run=dry_run
        self.commands=[]
    def path(self,value):
        return self.root/value.lstrip('/')
    def run(self,args,timeout=120,capture=False):
        self.commands.append(args)
        if self.dry_run:
            return ''
        result=subprocess.run(args,check=True,timeout=timeout,text=True,capture_output=capture)
        return result.stdout if capture else ''
    def origins(self):
        path=self.path('/etc/dmr-dashboard/environment')
        values=[]
        if path.is_file():
            for line in path.read_text(encoding='utf-8').splitlines():
                if line.startswith('DMR_PUBLIC_ORIGINS='):
                    values=[origin(item) for item in line.split('=',1)[1].split(',') if item]
        return sorted(set(values))
    @serialized_configuration
    def set_origins(self,add=(),remove=()):
        additions={origin(item) for item in add}
        removals={origin(item) for item in remove}
        values=sorted((set(self.origins()) | additions)-removals)
        path=self.path('/etc/dmr-dashboard/environment')
        path.parent.mkdir(parents=True,exist_ok=True)
        old=path.read_bytes() if path.is_file() else None
        lines=[line for line in (old or b'').decode('utf-8').splitlines() if not line.startswith('DMR_PUBLIC_ORIGINS=')]
        content='\n'.join(lines+['DMR_PUBLIC_ORIGINS='+','.join(values)])+'\n'
        write_atomic(path,content.encode(),0o644)
        try:
            self.run(['systemctl','restart','dmr-dashboard.service'])
        except (OSError,subprocess.SubprocessError):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                write_atomic(path,old,0o644)
            try:
                self.run(['systemctl','restart','dmr-dashboard.service'])
            except (OSError,subprocess.SubprocessError):
                pass
            raise
        return {'origins':values,'dry_run':self.dry_run}
    @serialized_configuration
    def cloudflare(self,token,url=None):
        return self.configure_cloudflare(token, url, enable=True)

    def configure_cloudflare(self, token, url=None, *, enable=False):
        """Apply under the caller's configuration lock."""
        url=origin(url) if url is not None else None
        if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_+/=.-]{20,8192}',token):
            raise ValueError('Tunnel token 格式错误')
        group=None
        if not self.dry_run:
            import grp
            try:
                group=grp.getgrnam('cloudflared').gr_gid
            except KeyError:
                raise ValueError('cloudflared 服务账户未安装') from None
        directory=self.path('/etc/cloudflared')
        directory.mkdir(parents=True,exist_ok=True)
        os.chmod(directory,0o750)
        if group is not None:
            os.chown(directory,0,group)
        path=directory/'token'
        environment=self.path('/etc/dmr-dashboard/environment')
        old_token=path.read_bytes() if path.is_file() else None
        old_environment=environment.read_bytes() if environment.is_file() else None
        try:
            write_atomic(path,(token+'\n').encode(),0o640)
            if group is not None:
                os.chown(path,0,group)
            result=self.set_origins(add=[url]) if url is not None else {
                "origins":self.origins(),"dry_run":self.dry_run}
            if enable:
                self.run(['systemctl','enable','--now','dmr-cloudflared.service'])
            self.run(['systemctl','restart','dmr-cloudflared.service'], timeout=25)
        except (OSError,subprocess.SubprocessError):
            restore=[(path,old_token,0o640)]
            if url is not None:restore.append((environment,old_environment,0o644))
            for target,old,mode in restore:
                if old is None:
                    target.unlink(missing_ok=True)
                else:
                    write_atomic(target,old,mode)
            if group is not None and old_token is not None:
                os.chown(path,0,group)
            commands=[]
            if url is not None:commands.append(['systemctl','restart','dmr-dashboard.service'])
            commands.append(['systemctl','restart' if old_token is not None else 'stop','dmr-cloudflared.service'])
            for command in commands:
                try:
                    self.run(command, timeout=25)
                except (OSError,subprocess.SubprocessError):
                    pass
            raise
        return {**result,'cloudflare_configured':True,'note':'已请求启动服务；实际连接状态请另行检查'}
    def connector_status(self):
        installed = self.path('/usr/bin/cloudflared').is_file()
        configured = self.path('/etc/cloudflared/token').is_file()
        state = 'inactive'
        if installed and not self.dry_run:
            result = subprocess.run(
                ['systemctl', 'show', '--property=ActiveState', '--value', 'dmr-cloudflared.service'],
                capture_output=True, text=True, timeout=5, check=True)
            state = result.stdout.strip()
        return {'ok': True, 'installed': installed, 'configured': configured,
                'state': state if state in ('active', 'activating', 'inactive', 'failed') else 'unknown'}

    @serialized_configuration
    def tailscale_serve(self):
        status=json.loads(self.run(['tailscale','status','--json'],capture=True))
        hostname=status.get('Self',{}).get('DNSName','').rstrip('.')
        url=origin('https://'+hostname)
        self.run(['tailscale','serve','--bg','http://127.0.0.1:8080'])
        return self.set_origins(add=[url])
    def desktop(self):
        import pwd
        uid=pwd.getpwnam('dmr-screen').pw_uid
        runtime=self.path('/run/user/'+str(uid))
        if not self.dry_run and not (runtime/'bus').exists():
            raise ValueError('请先启动 dmr-screen 桌面会话')
        prefix=['runuser','-u','dmr-screen','--','env','XDG_RUNTIME_DIR=/run/user/'+str(uid),
                'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/'+str(uid)+'/bus','rpi-connect']
        self.run(prefix+['on'])
        self.run(prefix+['signin'],timeout=180)
        return {'note':'按终端链接完成自己账户的绑定；未绑定前不可远程连接'}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('/'),help='Fixture root; requires --dry-run')
    parser.add_argument('--dry-run',action='store_true')
    commands=parser.add_subparsers(dest='command',required=True)
    origins=commands.add_parser('origins');origins.add_argument('--add',action='append',default=[]);origins.add_argument('--remove',action='append',default=[])
    commands.add_parser('tailscale-login');commands.add_parser('tailscale-serve')
    cloudflare=commands.add_parser('cloudflare');cloudflare.add_argument('--origin',help='DMR HTTPS origin; omit for a homelab-only connector')
    commands.add_parser('desktop-login');commands.add_parser('status')
    args=parser.parse_args()
    if not args.dry_run and (args.root!=Path('/') or getattr(os,'geteuid',lambda:-1)()!=0):
        parser.error('请在目标树莓派上用 sudo 运行；测试根目录仅限 dry-run')
    if args.dry_run and args.root==Path('/'):
        parser.error('dry-run 需要指定隔离的 --root 测试目录')
    config=RemoteConfig(args.root,args.dry_run)
    try:
        if args.command=='origins':
            result=config.set_origins(args.add,args.remove) if args.add or args.remove else {'origins':config.origins()}
        elif args.command=='tailscale-login':
            config.run(['systemctl','enable','--now','tailscaled.service'])
            config.run(['tailscale','up','--accept-dns=false'],timeout=180)
            result={'note':'完成账户授权后运行 dmr-remote tailscale-serve'}
        elif args.command=='tailscale-serve':
            if args.dry_run:
                raise ValueError('tailscale-serve 需要已登录的目标设备')
            result=config.tailscale_serve()
        elif args.command=='cloudflare':
            result=config.cloudflare(getpass.getpass('Cloudflare Tunnel token（输入不回显）: '),args.origin)
        elif args.command=='desktop-login':
            result=config.desktop()
        else:
            result={'origins':config.origins(),'services':{}}
            if not args.dry_run:
                for name in ('tailscaled','dmr-cloudflared','ddclient'):
                    output=subprocess.run(['systemctl','is-active',name+'.service'],capture_output=True,text=True,timeout=5)
                    result['services'][name]=output.stdout.strip()
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError,OSError,subprocess.SubprocessError):
        parser.exit(1,'远程配置未确认成功；请检查服务状态与自己的账户配置。\n')

if __name__=='__main__':
    main()