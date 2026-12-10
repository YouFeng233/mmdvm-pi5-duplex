"""Only the marked NIC-less guest can inject a real migration SIGKILL."""
import os,platform,signal,sys
from pathlib import Path
if not (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
        and 'dmr.launcher_test=1' in Path('/proc/cmdline').read_text()
        and set(os.listdir('/sys/class/net'))=={'lo'}
        and all(Path('/etc/'+n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-launcher-selftest-image'))
        and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text()):
    raise SystemExit('Requires an explicitly marked disposable launcher worker')
sys.path.insert(0,'/usr/local/lib/dmr-runtime-migration')
import runtime_migrate as migration
migration.live_bootstrap()
from runtime_store import RuntimeStore
original=RuntimeStore.install
def install(self,*args,**kwargs):
    def cut(phase):
        if phase=='launcher_staged':os.kill(os.getpid(),signal.SIGKILL)
    kwargs['hook']=cut
    return original(self,*args,**kwargs)
RuntimeStore.install=install
raise SystemExit(migration.main(['install','/usr/local/lib/dmr-launcher-fixture/kill.zip']))
