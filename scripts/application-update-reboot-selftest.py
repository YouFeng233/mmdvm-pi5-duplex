#!/usr/bin/python3
"""Resume a disposable VM after a forced stop with an activated update pending."""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

ROOT=Path('/var/lib/dmr-update-reboot-selftest')
checks={}
def require(name,value):
    checks[name]=bool(value)
    if not value:raise RuntimeError(name)
def health(version):
    connection=http.client.HTTPConnection('127.0.0.1',8080,timeout=3)
    try:
        connection.request('GET','/api/health');response=connection.getresponse()
        body=json.loads(response.read(4096))
        return response.status==200 and body.get('application_version')==version
    finally:connection.close()
def wait(fn):
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        try:
            if fn():return True
        except (OSError,ValueError,http.client.HTTPException):pass
        time.sleep(1)
    return False
def properties(unit,names):
    result=subprocess.run(['systemctl','show',unit,'--property='+','.join(names)],check=True,capture_output=True,text=True,timeout=10)
    return dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
def main():
    require('disposable_resume_guard',os.geteuid()==0 and Path('/etc/dmr-reboot-selftest-image').is_file() and Path('/etc/dmr-ui-selftest-image').is_file())
    expected=json.loads((ROOT/'expected.json').read_text())
    require('healthy_previous_version_after_reboot',wait(lambda:health(expected['version'])))
    recovery=properties('dmr-app-recover.service',('ActiveState','Result','ActiveEnterTimestampMonotonic'))
    require('boot_recovery_unit_succeeded',recovery.get('ActiveState')=='active' and recovery.get('Result')=='success')
    entered=int(recovery['ActiveEnterTimestampMonotonic'])
    for unit in ('dmr-control.service','dmr-dashboard.service'):
        app=properties(unit,('ActiveState','ExecMainStartTimestampMonotonic'))
        require(unit.split('.')[0]+'_started_after_recovery',app.get('ActiveState')=='active' and int(app['ExecMainStartTimestampMonotonic'])>=entered>0)
    base=Path('/var/lib/dmr-updates')
    require('pending_journals_cleared',not (base/'pending.json').exists() and not (base/'job.json').exists())
    result=json.loads((base/'last-result.json').read_text())
    require('boot_policy_restored_previous',result.get('recovered') is True and result.get('kept_committed_program') is False and result.get('boot_service_policy') is True and result.get('staged_id')==expected['staged_id'])
    require('highest_sequence_preserved',json.loads((base/'state.json').read_text())['highest_sequence']==expected['sequence'])
    with closing(sqlite3.connect('file:/var/lib/dmr-dashboard/auth.sqlite?mode=ro',uri=True)) as db:
        rows=db.execute('SELECT name,salt,password FROM users ORDER BY name').fetchall()
    require('account_credentials_preserved',hashlib.sha256(json.dumps(rows).encode()).hexdigest()==expected['users_sha256'])
    actual={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('/etc/mmdvm-dmr').iterdir() if p.is_file() and not p.is_symlink()}
    require('device_configuration_preserved',actual==expected['settings_sha256'])
    require('checkpoint_completed',json.loads((ROOT/'first-boot.json').read_text())['passed'] is True)

if __name__=='__main__':
    error=None
    try:main()
    except Exception as exc:checks['completed_without_exception']=False;error=type(exc).__name__+': '+str(exc)
    try:result=json.loads((ROOT/'first-boot.json').read_text())
    except (OSError,ValueError):result={'checks':{},'details':{},'environment':'ARM64 QEMU abrupt-stop recovery'}
    result['checks'].update({'application_reboot_'+name:value for name,value in checks.items()})
    result['details']['application_reboot_recovery']={'forced_vm_stop':True,'physical_power_cut':False,'second_boot':True,'error':error}
    result['passed']=bool(result['checks']) and all(result['checks'].values())
    result['shutdown_verified']=False
    print('DMR_GUI_SELFTEST='+json.dumps(result),flush=True)
    raise SystemExit(0 if result['passed'] else 1)
