#!/usr/bin/python3
"""Actual HTTP/systemd reboot in a disposable, networkless ARM64 VM only."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0,'/opt/dmr-dashboard')
ROOT=Path('/var/lib/dmr-power-selftest')
checks={}
def require(name,value):
    checks[name]=bool(value)
    if not value:raise RuntimeError(name)
def wait(fn,seconds=240):
    deadline=time.monotonic()+seconds;last=None
    while time.monotonic()<deadline:
        try:
            value=fn()
            if value:return value
        except (OSError,ValueError,http.client.HTTPException) as error:last=type(error).__name__
        time.sleep(2)
    raise RuntimeError('Condition timed out: '+str(last))
def api(path,data=None,credentials=None):
    c=http.client.HTTPConnection('127.0.0.1',8080,timeout=60)
    headers={'Origin':'http://127.0.0.1:8080','Content-Type':'application/json',**(credentials or {})}
    try:
        c.request('POST' if data is not None else 'GET',path,json.dumps(data) if data is not None else None,headers)
        r=c.getresponse();raw=r.read(65537)
        if len(raw)>65536:raise ValueError('Response too large')
        return r.status,dict(r.getheaders()),json.loads(raw)
    finally:c.close()
def health():
    status,_,value=api('/api/health')
    return status==200 and value.get('status')=='ready'
def credentials_hash():
    with sqlite3.connect('file:/var/lib/dmr-dashboard/auth.sqlite?mode=ro',uri=True) as db:
        rows=db.execute('SELECT name,salt,password FROM users ORDER BY name').fetchall()
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()
def config_hash():
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in Path('/etc/mmdvm-dmr').iterdir() if p.is_file() and not p.is_symlink()}
def main():
    require('disposable_vm_only',os.geteuid()==0 and Path('/etc/dmr-power-selftest-image').is_file() and Path('/etc/dmr-ui-selftest-image').is_file())
    require('no_physical_radio','Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
    wait(health)
    ROOT.mkdir(exist_ok=True,mode=0o700)
    checkpoint=ROOT/'checkpoint.json'
    if checkpoint.exists():
        prior=json.loads(checkpoint.read_text())
        require('actual_boot_id_changed',Path('/proc/sys/kernel/random/boot_id').read_text().strip()!=prior['boot_id'])
        def recovered():
            status,_,body=api('/api/power/recovery',{'receipt':prior['receipt']})
            return status==200 and body.get('phase')=='recovered' and body.get('boot_changed') and body.get('services_restored')
        require('recovery_receipt_confirms_real_services',wait(recovered))
        require('administrator_account_survives',credentials_hash()==prior['credentials_sha256'])
        require('radio_configuration_survives',config_hash()==prior['configuration_sha256'])
        require('web_login_invalidated_after_boot',api('/api/session')[2]['authenticated'] is False)
        for unit in ('dmr-dashboard','dmr-control','mmdvm-dmr-host','mmdvm-dmr-gateway','netdata'):
            require(unit+'_active_after_reboot',subprocess.run(['systemctl','is-active','--quiet',unit]).returncode==0)
        checks.update(prior['checks'])
        report={'passed':all(checks.values()),'checks':checks,'environment':'ARM64 QEMU raspi4b with native Host NullController, no external network','physical_rf_test':False,'recording_queue_test':'Pending real recorder implementation; no dummy queue counted as acceptance'}
        (ROOT/'result.json').write_text(json.dumps(report))
        print('DMR_POWER_SELFTEST='+json.dumps(report),flush=True)
        subprocess.run(['systemctl','poweroff','--no-block'],check=True)
        return
    account={'username':'synthetic_power','password':'SYNTHETIC-VM-power-password'}
    require('bootstrap_vm_account',api('/api/bootstrap',account)[0]==200)
    status,headers,body=api('/api/login',account)
    require('vm_admin_login',status==200)
    credentials={'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':body['csrf']}
    def idle():
        status,_,value=api('/api/power',credentials=credentials)
        return status==200 and value.get('can_prepare')
    require('real_guard_admits_idle_null_modem',wait(idle))
    require('confirmation_required',api('/api/power/reboot',{'confirmation':'A'*43},credentials)[0]==400)
    status,_,prepared=api('/api/power/prepare',{},credentials)
    require('real_prepare_does_not_reboot',status==200 and isinstance(prepared.get('confirmation'),str))
    checkpoint.write_text(json.dumps({'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'receipt':prepared['receipt'],'credentials_sha256':credentials_hash(),'configuration_sha256':config_hash(),'checks':checks}))
    checkpoint.chmod(0o600)
    with checkpoint.open('rb') as f:os.fsync(f.fileno())
    status,_,accepted=api('/api/power/reboot',{'confirmation':prepared['confirmation']},credentials)
    require('confirmed_reboot_accepted',status==200 and accepted.get('accepted'))
    print('DMR_POWER_STAGE=confirmed_guest_reboot_requested',flush=True)
    time.sleep(180)
    raise RuntimeError('Guest reboot did not terminate the first-boot test')

if __name__=='__main__':
    try:main()
    except Exception as error:
        checks['completed_without_exception']=False
        print('DMR_POWER_SELFTEST='+json.dumps({'passed':False,'checks':checks,'error':type(error).__name__+': '+str(error)}),flush=True)
        subprocess.run(['journalctl','-u','dmr-system-reboot','-u','dmr-control','-u','mmdvm-dmr-host','--no-pager','-n','45'])
        subprocess.run(['systemctl','poweroff','--no-block'])
        raise SystemExit(1)
