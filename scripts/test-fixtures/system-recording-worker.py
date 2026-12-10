#!/usr/bin/python3 -B
"""Real APT delegation and test-only SIGKILL; uniquely marked NIC-less guest."""
import json,os,platform,signal,sys,subprocess
from pathlib import Path
def authorized():
    return (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
            and 'dmr.system_recording_test=1' in Path('/proc/cmdline').read_text()
            and set(os.listdir('/sys/class/net'))=={'lo'}
            and all(Path('/etc/'+n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-system-recording-selftest-image'))
            and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
if __name__=='__main__' and not authorized():raise SystemExit('Requires an explicitly marked disposable system recording worker')
sys.path.insert(0,'/usr/lib/dmr-updater')
if __name__=='__main__':
    from dmr_dashboard import system_updates as system
    original=system._run;save=system._save
    def observed(root,args,runner=None,timeout=120):
        path=Path('/var/lib/dmr-system-selftest/commands.jsonl')
        with path.open('a') as f:f.write(json.dumps(args)+'\n');f.flush();os.fsync(f.fileno())
        try:return original(root,args,runner=runner,timeout=timeout)
        except subprocess.CalledProcessError as error:
            print('DMR_PRIVATE_APT_FAILURE='+json.dumps({'stdout':error.stdout,'stderr':error.stderr}),file=sys.stderr,flush=True)
            raise
    system._run=observed
    def checkpoint(root,identifier,phase,*args,**kwargs):
        save(root,identifier,phase,*args,**kwargs)
        if sys.argv[1]=='kill' and phase=='installing' and kwargs.get('maintenance',{}).get('packages_complete'):
            os.kill(os.getpid(),signal.SIGKILL)
    system._save=checkpoint
    print(json.dumps(system.plan(Path('/')) if sys.argv[1]=='plan' else system.install(Path('/'),sys.argv[2])),flush=True)
