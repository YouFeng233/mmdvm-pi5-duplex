"""Preflight signed native programs as the unprivileged radio service account."""
import json
import os
from pathlib import Path
import subprocess
from . import update_bundle as bundles


def changed(profile,root=Path('/')):
    """Only byte-identical signed cores may remain running during an app update."""
    import hashlib
    for name,entry in profile['components'].items():
        path=Path(root)/'opt/dmr-dashboard/dmr_dashboard/native'/name
        try:data=bundles._read_regular(path,bundles.MAX_FILE,trusted=True)
        except FileNotFoundError:return True
        if hashlib.sha256(data).hexdigest()!=entry['sha256']:return True
    return False


def preflight(candidate,profile,root=Path('/'),*,runner=None):
    if runner is None and Path(root)!=Path('/'):raise ValueError('Native fixture preflight requires an explicit runner')
    run=runner or subprocess.run
    options={'capture_output':True,'text':True,'timeout':5,'env':{'PATH':'/usr/bin:/bin','LANG':'C'}}
    if runner is None:options.update(user='mmdvm',group='mmdvm')
    for name,entry in profile['components'].items():
        result=run([str(Path(candidate)/'native'/name),'--version'],**options)
        if result.returncode or (result.stdout+result.stderr).strip()!=entry['version']:raise ValueError('DMR核心版本或依赖检查失败；未启用候选版本')
    privacy=Path(root)/'etc/mmdvm-dmr/Privacy.json'
    enabled=False
    if privacy.exists():
        value=bundles._json(bundles._read_regular(privacy,1024,trusted=True,secret=True))
        if not isinstance(value,dict) or set(value)!={'enabled'} or type(value['enabled']) is not bool:raise ValueError('加密配置状态无效')
        enabled=value['enabled']
    if enabled:
        result=run([str(Path(candidate)/'native/MMDVM-Host'),'--capabilities'],**options)
        try:value=json.loads(result.stdout) if result.returncode==0 else {}
        except ValueError:value={}
        required={'schema':1,'experimental':True,'reverse_decryption':False,'rf_privacy_downlink':True,'privacy_transaction_guard':True,'algorithm':'dmra-aes256'}
        if not isinstance(value,dict) or any(type(value.get(k)) is not type(v) or value.get(k)!=v for k,v in required.items()):raise ValueError('候选核心不兼容已启用的加密配置；未安装')


def layout_ready(root=Path('/')):
    return all((Path(root)/('usr/local/bin/'+name)).is_symlink() and
               os.readlink(Path(root)/('usr/local/bin/'+name))=='/opt/dmr-dashboard/dmr_dashboard/native/'+name
               for name in ('MMDVM-Host','DMRGateway'))



def install_factory_links(root,profile):
    """Factory-only adoption of already provenance-checked native programs."""
    import hashlib
    import uuid
    root=Path(root)
    if os.environ.get('DMR_IMAGE_BUILD')!='1' or root.resolve()==Path('/') or (root/'etc/mmdvm-dmr/configured').exists():raise ValueError('Offline clean factory core layout required')
    if set(profile['components'])!={'MMDVM-Host','DMRGateway'}:raise ValueError('Complete core pair required')
    binary_dir=bundles._under(root,'usr/local/bin')
    for name,entry in profile['components'].items():
        native=bundles._under(root,'opt/dmr-dashboard/dmr_dashboard/native/'+name)
        if hashlib.sha256(bundles._read_regular(native,bundles.MAX_FILE,trusted=True)).hexdigest()!=entry['sha256'] or native.stat().st_mode&0o111!=0o111:raise ValueError('Signed native program differs')
        original=binary_dir/name
        if original.is_symlink():
            if os.readlink(original)!='/opt/dmr-dashboard/dmr_dashboard/native/'+name:raise ValueError('Unrecognized native program link')
            data=bundles._read_regular(native,bundles.MAX_FILE,trusted=True)
        else:data=bundles._read_regular(original,bundles.MAX_FILE,trusted=True)
        if hashlib.sha256(data).hexdigest()!=entry['sha256']:raise ValueError('Installed core build differs from signed release')
    for name in profile['components']:
        path=binary_dir/('.dmr-core-'+uuid.uuid4().hex)
        try:
            path.symlink_to('/opt/dmr-dashboard/dmr_dashboard/native/'+name)
            os.replace(path,binary_dir/name);bundles._sync_directory(binary_dir)
        finally:path.unlink(missing_ok=True)
    if not layout_ready(root):raise ValueError('Native software layout verification failed')
