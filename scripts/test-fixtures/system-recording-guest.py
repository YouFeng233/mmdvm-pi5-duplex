#!/usr/bin/python3 -B
"""Actual signed APT, recorder systemd and two boots in a disposable clone."""
import functools,hashlib,http.client,http.server,json,os,platform,signal,sqlite3,subprocess,sys,threading,time
from pathlib import Path
def authorized():
    return (os.name=='posix' and os.geteuid()==0 and platform.machine()=='aarch64'
            and 'dmr.system_recording_test=1' in Path('/proc/cmdline').read_text()
            and set(os.listdir('/sys/class/net'))=={'lo'}
            and all(Path('/etc/'+n).is_file() for n in ('dmr-ui-selftest-image','dmr-power-selftest-image','dmr-system-recording-selftest-image'))
            and 'Protocol=null' in Path('/etc/mmdvm-dmr/Host.ini').read_text())
if __name__=='__main__' and not authorized():raise SystemExit('Requires an explicitly marked disposable system recording guest')
sys.dont_write_bytecode=True;sys.path.insert(0,'/usr/lib/dmr-updater')
ROOT=Path('/var/lib/dmr-system-selftest');FIXTURE=Path('/usr/local/lib/dmr-system-recording-fixture');checks={}
def check(name,value):
    checks[name]=bool(value);print('DMR_SYSTEM_RECORDING_CHECK='+json.dumps({name:bool(value)}),flush=True)
    if not value:raise RuntimeError(name)
def command(args,*,expected=0):
    result=subprocess.run(args,capture_output=True,text=True,timeout=240)
    (ROOT/('command-'+str(len(list(ROOT.glob('command-*.log'))))+'.log')).write_text(result.stdout+result.stderr)
    if result.returncode!=expected:
        print('DMR_SYSTEM_PRIVATE_COMMAND='+result.stdout[-4000:]+result.stderr[-8000:],flush=True)
        raise RuntimeError('Unexpected command exit '+str(result.returncode))
    return result.stdout
def wait(fn,seconds=180):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            if fn():return True
        except (OSError,ValueError,subprocess.SubprocessError,http.client.HTTPException):pass
        time.sleep(.5)
    raise RuntimeError('Test condition timed out')
def health():
    c=http.client.HTTPConnection('127.0.0.1',8080,timeout=3)
    try:c.request('GET','/api/health');r=c.getresponse();return r.status==200 and json.loads(r.read(4096)).get('status')=='ready'
    finally:c.close()
def radio():
    return {u:command(['/usr/bin/systemctl','show','--property=MainPID,InvocationID,NRestarts','--',u]) for u in ('mmdvm-dmr-host.service','mmdvm-dmr-gateway.service')}
def data():
    folder=Path('/var/lib/dmr-recordings')
    hashes={str(p.relative_to(folder)):hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob('*') if p.suffix in ('.wav','.json')}
    dbfile=next(folder.glob('index.sqlite3'))
    with sqlite3.connect('file:'+str(dbfile)+'?mode=ro',uri=True) as db:
        rows=db.execute('SELECT id,archive,metadata FROM recordings ORDER BY id').fetchall()
        tickets=db.execute('SELECT id,payload FROM recording_archives ORDER BY id').fetchall()
    return {'files':hashes,'recordings':[list(row) for row in rows],'tickets':[list(row) for row in tickets]}
def package_version():
    return command(['/usr/bin/dpkg-query','-W','-f='+chr(36)+'{Version}','linux-dmr-system-selftest']).strip()
def boot_id():return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
def mutation_count():
    path=ROOT/'commands.jsonl'
    return sum('--no-download' in json.loads(line) for line in path.read_text().splitlines()) if path.exists() else 0
def plan():
    return json.loads(command(['/usr/bin/python3','-B',str(FIXTURE/'worker.py'),'plan']))['plan_id']
def install(identifier,*,expected=0):
    return command(['/usr/local/sbin/dmr-system-update','install',identifier],expected=expected)
def reset_package(system,rec,identifier):
    # Test-baseline reset only, not a maintenance recovery or rollback.
    from dmr_dashboard.maintenance import configuration_lock
    co=system.SystemRecording(Path('/'),recording=rec,services=rec.services)
    job=system.read_job(Path('/'));check('reset_requires_completed_job_'+identifier,job['phase']=='succeeded')
    with configuration_lock('/run/lock/dmr-updates.lock'):
        with rec.guard(timeout=15):
            state=rec.snapshot();co.block(identifier);rec.pause(identifier);rec.stop(state)
        command(['/usr/bin/dpkg','-i',str(FIXTURE/'repo/debian/pool/main/d/linux-dmr-system-selftest/linux-dmr-system-selftest_1.0_all.deb')])
        history=FIXTURE/('completed-'+job['plan_id']+'.json')
        Path('/var/lib/dmr-updates/system-job.json').rename(history)
        co.restore(identifier,{'recording':state,'packages_complete':True});rec.unpause(identifier)
    check('reset_only_fake_package_'+identifier,package_version()=='1.0')
def main():
    from dmr_dashboard import system_updates as system
    from dmr_dashboard.update_worker import SystemdServices,RecordingMaintenance,recording_status
    from dmr_dashboard.maintenance import configuration_lock
    services=SystemdServices();rec=RecordingMaintenance(Path('/'),services);co=system.SystemRecording(Path('/'),services=services,recording=rec)
    ROOT.mkdir(exist_ok=True);wait(health)
    handler=functools.partial(http.server.SimpleHTTPRequestHandler,directory=str(FIXTURE/'repo'))
    server=http.server.ThreadingHTTPServer(('127.0.0.1',80),handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    checkpoint=ROOT/'checkpoint.json'
    before_radio=radio()
    if checkpoint.exists():
        old=json.loads(checkpoint.read_text());checks.update(old['checks'])
        check('actual_second_kernel_boot',boot_id()!=old['boot_id'])
        check('persistent_fence_survives_boot',co.blocked_id()==old['plan_id'])
        check('volatile_pause_did_not_survive_boot',rec.pause_id() is None)
        wait(lambda:command(['/usr/bin/systemctl','show','--property=ActiveState','--value','dmr-recording.service']).strip()=='failed',seconds=90)
        check('recorder_start_blocked_but_web_ready',health() and not services.state('dmr-recording.service'))
        check('files_and_queue_survive_actual_boot',data()==old['data'])
        count=mutation_count()
        command(['/usr/bin/python3','-B',str(FIXTURE/'worker.py'),'resume',old['plan_id']])
        check('resume_does_not_replay_verified_apt_install',mutation_count()==count)
        wait(lambda:recording_status(Path('/')).get('ready') is True)
        job=system.read_job(Path('/'))
        check('restored_after_actual_boot',job['phase']=='succeeded' and job['recording_restored'] and not job['reboot_required'])
        check('restoration_clears_both_pauses',co.blocked_id() is None and rec.pause_id() is None)
        check('boot_recovery_preserves_radio',radio()==before_radio)
        check('boot_recovery_preserves_files_and_queue',data()==old['data'])
        return {'passed':all(checks.values()),'checks':checks,'boots':2,'scope':'Real signed localhost APT/dpkg and ARM64 kernel/systemd recorder lifecycle; synthetic package/data, not a kernel replacement or physical RF test'}
    wait(lambda:recording_status(Path('/')).get('ready') is True)
    original=data()
    check('two_pending_synthetic_recordings_seeded',len(original['recordings'])==2 and len(original['tickets'])==2 and all(row[1]=='pending' for row in original['recordings']))
    check('initial_fake_package_version_one',package_version()=='1.0')
    pid=command(['/usr/bin/systemctl','show','--property=MainPID','--value','dmr-recording.service']).strip()
    check('actual_recorder_is_nonroot',int(next(x for x in Path('/proc/'+pid+'/status').read_text().splitlines() if x.startswith('Uid:')).split()[1])!=0)
    identifier=plan();value=json.loads(install(identifier))
    check('actual_signed_apt_upgrade_succeeds',value['updated'] and package_version()=='2.0')
    check('recorder_restored_after_upgrade',recording_status(Path('/')).get('ready') is True and co.blocked_id() is None)
    check('upgrade_preserves_radio',radio()==before_radio)
    check('upgrade_preserves_files_and_pending_queue',data()==original)
    reset_package(system,rec,'1'*32)
    identifier=plan();(ROOT/'fail').touch()
    install(identifier,expected=1)
    job=system.read_job(Path('/'))
    check('real_dpkg_postinst_failure_retained',job['phase']=='needs_attention' and not job['packages_complete'] and co.blocked_id()==identifier)
    check('failure_keeps_recorder_stopped',not services.state('dmr-recording.service'))
    check('failure_does_not_lose_pending_audio',data()==original)
    (ROOT/'fail').unlink();install(identifier)
    check('same_plan_repairs_real_halfconfigured_package',package_version()=='2.0' and system.read_job(Path('/'))['phase']=='succeeded')
    check('repair_preserves_radio_and_queue',radio()==before_radio and data()==original)
    reset_package(system,rec,'2'*32)
    identifier=plan()
    result=subprocess.run(['/usr/bin/python3','-B',str(FIXTURE/'worker.py'),'kill',identifier],capture_output=True,text=True,timeout=240)
    (ROOT/'kill-worker.log').write_text(result.stdout+result.stderr)
    check('actual_worker_sigkill',result.returncode==-signal.SIGKILL)
    job=system.read_job(Path('/'))
    check('sigkill_after_verified_package_phase',job['phase']=='installing' and job['packages_complete'] and not job['recording_restored'])
    check('sigkill_keeps_durable_fence',co.blocked_id()==identifier and rec.pause_id()==identifier)
    check('sigkill_preserves_radio_and_data',radio()==before_radio and data()==original)
    checkpoint.write_text(json.dumps({'checks':checks,'plan_id':identifier,'boot_id':boot_id(),'data':original,'mutation_count':mutation_count()})+'\n')
    with checkpoint.open('rb') as f:os.fsync(f.fileno())
    print('DMR_SYSTEM_RECORDING_CHECKPOINT='+json.dumps({'passed':True,'checks':checks,'awaiting_second_boot':True}),flush=True)
    return None
if __name__=='__main__':
    try:
        result=main()
        if result is not None:
            Path('/var/lib/dmr-system-selftest/result.json').write_text(json.dumps(result)+'\n')
            print('DMR_SYSTEM_RECORDING_RESULT='+json.dumps(result),flush=True)
    except Exception as error:
        import traceback
        traceback.print_exc();print('DMR_SYSTEM_RECORDING_RESULT='+json.dumps({'passed':False,'checks':checks,'error_type':type(error).__name__}),flush=True)
        subprocess.run(['/usr/bin/systemctl','status','dmr-recording','dmr-recording-prepare','dmr-control','dmr-dashboard','--no-pager'],check=False)
        subprocess.run(['/usr/bin/journalctl','-u','dmr-recording','-n','35','--no-pager'],check=False)
    subprocess.run(['/usr/bin/systemctl','poweroff'],check=False)
