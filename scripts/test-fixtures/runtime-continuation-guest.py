#!/usr/bin/python3
"""Continue the full test from the preserved post-recovery lab state."""
import json,os,platform,runpy,subprocess,sys
from pathlib import Path
if not (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
        and all(v in Path('/proc/cmdline').read_text() for v in ('dmr.runtime_migration_test=1','dmr.runtime_migration_recovery_test=1'))
        and set(os.listdir('/sys/class/net'))=={'lo'}
        and all(Path('/etc/'+v).is_file() for v in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-runtime-migration-selftest-image','dmr-runtime-recovery-selftest-image'))
        and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text()):raise SystemExit('Requires an explicitly marked disposable runtime continuation guest')
fixture={}
try:
    fixture=runpy.run_path('/usr/local/lib/dmr-runtime-fixture/full-migration-guest.py',run_name='runtime_helpers')
    result=fixture['main']()
except Exception as error:
    import traceback
    traceback.print_exc();result={'passed':False,'checks':fixture.get('checks',{}),'error_type':type(error).__name__}
    for path in Path('/run/dmr-runtime-selftest').glob('*worker.log'):
        print('DMR_PRIVATE_WORKER_LOG='+path.name,flush=True);print(path.read_text(errors='replace')[-18000:],flush=True)
print('DMR_RUNTIME_VM_SELFTEST='+json.dumps(result),flush=True)
Path('/var/lib/dmr-runtime-continuation-result.json').write_text(json.dumps(result)+'\n')
subprocess.run(['systemctl','poweroff'],check=False)