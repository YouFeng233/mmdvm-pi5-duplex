"""Private RF keys and recoverable, fixed-file Host configuration transactions."""
import base64
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

MAGIC = b'DMRAES1\n'
HOST_UNIT = 'mmdvm-dmr-host.service'
FILES = ('RFPrivacy.key', 'Privacy.json', 'Host.ini')

class PrivacyManager:
    def __init__(self, root, dry_run=False, binary=Path('/usr/local/bin/MMDVM-Host'), owner_uid=None, owner_gid=None, runner=subprocess.run):
        self.root = Path(root).absolute()
        self.pending = self.root / '.RFPrivacy.pending'
        self.binary, self.dry_run, self.runner = Path(binary), dry_run, runner
        if owner_uid is None:
            if dry_run: owner_uid = getattr(os, 'getuid', lambda: 0)()
            else:
                import pwd
                owner_uid = pwd.getpwnam('mmdvm').pw_uid
        self.owner_uid = owner_uid
        if owner_gid is None and not dry_run:
            import grp
            owner_gid = grp.getgrnam('mmdvm').gr_gid
        self.owner_gid = owner_gid

    def _sync(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)

    def _read(self, name, private=False):
        path = self.root / name
        try: fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError: return None
        try:
            info = os.fstat(fd)
            limit = 262144 if name == self.pending.name else 32768
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
                raise ValueError('加密配置文件无效')
            if private and (stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != (self.owner_uid if name == 'RFPrivacy.key' else os.geteuid())):
                raise ValueError('加密配置文件权限无效')
            with os.fdopen(fd, 'rb', closefd=False) as stream: return stream.read(limit+1)
        finally: os.close(fd)

    def _write(self, name, data):
        path = self.root / name
        if data is None:
            path.unlink(missing_ok=True); self._sync(); return
        fd, temporary = tempfile.mkstemp(prefix='.privacy-', dir=self.root)
        try:
            os.fchmod(fd, 0o640 if name == 'Host.ini' else 0o600)
            if not self.dry_run:
                if name == 'RFPrivacy.key': os.fchown(fd, self.owner_uid, -1)
                elif name == 'Host.ini': os.fchown(fd, 0, self.owner_gid)
            with os.fdopen(fd, 'wb', closefd=False) as stream:
                stream.write(data); stream.flush(); os.fsync(fd)
            os.replace(temporary, path); self._sync()
        finally:
            os.close(fd)
            if os.path.exists(temporary): os.unlink(temporary)

    def capabilities(self):
        try:
            result = self.runner([str(self.binary), '--capabilities'], capture_output=True, text=True, timeout=3)
            caps = json.loads(result.stdout) if result.returncode == 0 else {}
            return isinstance(caps, dict) and type(caps.get('schema')) is int and caps.get('schema') == 1 and caps.get('experimental') is True and caps.get('reverse_decryption') is False and caps.get('rf_privacy_downlink') is True and caps.get('privacy_transaction_guard') is True and caps.get('algorithm') == 'dmra-aes256'
        except (OSError, ValueError, subprocess.SubprocessError): return False

    def enabled(self):
        raw = self._read('Privacy.json', True)
        if raw is None: return False
        try: value = json.loads(raw)
        except ValueError: raise ValueError('加密配置文件无效') from None
        if not isinstance(value, dict) or set(value) != {'enabled'} or type(value['enabled']) is not bool:
            raise ValueError('加密配置文件无效')
        return value['enabled']

    @staticmethod
    def _valid_key(blob):
        return blob is not None and len(blob) == 41 and blob[:8] == MAGIC

    def status(self):
        try: key = self._read('RFPrivacy.key', True); valid = self._valid_key(key)
        except (OSError, ValueError): key = None; valid = False
        return {'ok': True, 'enabled': self.enabled(), 'key_present': os.path.lexists(self.root / 'RFPrivacy.key'),
                'key_valid': valid, 'key_id': key[8] if valid else 1, 'capable': self.capabilities(),
                'experimental': True, 'algorithm': 'dmra-aes256', 'reverse_decryption': False,
                'recovery_required': os.path.lexists(self.pending)}

    def decorate_host(self, text, enabled=None):
        if enabled is None:
            if os.path.lexists(self.pending): raise ValueError('加密配置等待恢复')
            enabled = self.enabled()
        # Remove only our fixed DMR section keys before inserting the policy.
        lines = text.splitlines(keepends=True); section = ''; cleaned = []
        for line in lines:
            if line.strip().startswith('['): section = line.strip()
            if section == '[DMR]' and line.split('=', 1)[0].strip() in ('PrivacyEnable', 'PrivacyKeyFile', 'PrivacyStateDirectory'): continue
            cleaned.append(line)
        text = ''.join(cleaned)
        if not enabled: return text
        if not self.capabilities(): raise ValueError('当前核心不支持受保护的射频加密配置')
        key = str(self.root / 'RFPrivacy.key')
        if any(c in key for c in '\r\n\x00'): raise ValueError('加密配置路径无效')
        if text.count('[DMR]\n') != 1: raise ValueError('尚未完成电台配置')
        return text.replace('[DMR]\n', '[DMR]\nPrivacyEnable=1\nPrivacyKeyFile='+key+'\nPrivacyStateDirectory=/var/lib/mmdvm-dmr/privacy\n')

    def _active(self):
        if self.dry_run: return False
        result = self.runner(['systemctl', 'is-active', '--quiet', HOST_UNIT], capture_output=True, timeout=5)
        if result.returncode not in (0, 3): raise ValueError('无法确认 Host 服务状态')
        return result.returncode == 0

    def _stop(self):
        if self.dry_run: return
        self.runner(['systemctl', 'stop', HOST_UNIT], check=True, capture_output=True, timeout=20)
        if self._active(): raise ValueError('Host 服务尚未停止')

    def _start(self):
        if self.dry_run: return
        self.runner(['systemctl', 'start', HOST_UNIT], check=True, capture_output=True, timeout=20)
        if not self._active(): raise ValueError('Host 服务未能启动')

    def _journal(self, snapshots, restart):
        return json.dumps({'schema': 1, 'restart': restart, 'files': {name: base64.b64encode(value).decode('ascii') if value is not None else None for name,value in snapshots.items()}}, separators=(',', ':')).encode()

    def recover(self):
        """Called by the root controller on startup, or before retrying an apply."""
        if not os.path.lexists(self.pending): return False
        try:
            data = json.loads(self._read(self.pending.name, True))
            if set(data) != {'schema','restart','files'} or data['schema'] != 1 or type(data['restart']) is not bool or set(data['files']) != set(FILES): raise ValueError()
            snapshots = {}
            for name,value in data['files'].items():
                if value is None: snapshots[name] = None
                elif isinstance(value,str): snapshots[name] = base64.b64decode(value, validate=True)
                else: raise ValueError()
            if any(value is not None and len(value)>32768 for value in snapshots.values()): raise ValueError()
            self._stop()
            for name in FILES: self._write(name, snapshots[name])
            self._write(self.pending.name, None)
            if data['restart']: self._start()
            return True
        except Exception: raise ValueError('加密配置恢复失败；Host 启动保护仍需检查') from None

    def apply(self, data):
        if not isinstance(data,dict) or set(data)-{'enabled','key_id','key_hex','delete_key'} or type(data.get('enabled')) is not bool or type(data.get('key_id')) is not int or not 0<=data['key_id']<=255 or type(data.get('delete_key',False)) is not bool or not isinstance(data.get('key_hex',''),str):
            raise ValueError('加密配置字段无效')
        enabled, delete = data['enabled'], data.get('delete_key',False)
        value = data.get('key_hex','').strip()
        if value and not re.fullmatch('[0-9a-fA-F]{64}',value): raise ValueError('AES 密钥须为 64 位十六进制')
        if delete and (enabled or value): raise ValueError('删除密钥前须关闭加密并清空密钥输入')
        if not (self.root/'configured').is_file(): raise ValueError('请先完成电台配置')
        if self.recover(): raise ValueError('已恢复先前加密配置，请刷新后重新保存')
        old = {name: self._read(name, name!='Host.ini') for name in FILES}
        if old['Host.ini'] is None: raise ValueError('尚未完成电台配置')
        key = old['RFPrivacy.key']
        if delete: key = None
        elif value: key = MAGIC + bytes([data['key_id']]) + bytes.fromhex(value)
        elif self._valid_key(key): key = MAGIC + bytes([data['key_id']]) + key[9:]
        elif key is not None: raise ValueError('已保存密钥无效；请替换或明确删除')
        if enabled and not self._valid_key(key): raise ValueError('启用加密前须保存有效密钥')
        if (enabled or value) and not self.capabilities(): raise ValueError('当前核心不支持受保护的射频加密配置')
        host = self.decorate_host(old['Host.ini'].decode('utf-8'), enabled).encode()
        new = {'RFPrivacy.key': key, 'Privacy.json': json.dumps({'enabled':enabled},separators=(',',':')).encode()+b'\n', 'Host.ini':host}
        changed = any(new[name]!=old[name] for name in FILES)
        if not changed: return {**self.status(), 'host_restarted':False, 'unchanged':True, 'dry_run':self.dry_run}
        restart = self._active(); journal = self._journal(old,restart)
        try:
            self._write(self.pending.name,journal)
            self._stop()
            for name in FILES: self._write(name,new[name])
            self._write(self.pending.name,None)
            if restart: self._start()
        except Exception:
            try:
                if not os.path.lexists(self.pending): self._write(self.pending.name,journal)
                self.recover()
            except Exception: raise ValueError('加密配置应用失败；请检查恢复状态') from None
            raise ValueError('加密配置应用失败，已恢复先前配置') from None
        return {**self.status(), 'host_restarted':restart, 'dry_run':self.dry_run}
