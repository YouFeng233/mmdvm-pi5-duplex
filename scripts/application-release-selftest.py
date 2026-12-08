#!/usr/bin/python3
"""Install a real release-signed application in a disposable networkless GUI VM."""
import base64,hashlib,http.client,json,os,re,sqlite3,subprocess,sys,time
from pathlib import Path
checks={};details={}
def require(name,value):
 checks[name]=bool(value)
 if not value:raise RuntimeError(name)
def api(path,data=None,credentials=None):
 c=http.client.HTTPConnection('127.0.0.1',8080,timeout=10)
 headers={'Origin':'http://127.0.0.1:8080','Content-Type':'application/json',**(credentials or {})}
 try:
  c.request('POST' if data is not None else 'GET',path,json.dumps(data) if data is not None else None,headers);r=c.getresponse();body=r.read(65537)
  if len(body)>65536:raise ValueError('Response too large')
  return r.status,dict(r.getheaders()),json.loads(body)
 finally:c.close()
def login(account):
 status,headers,_=api('/api/login',account);require('administrator_login',status==200)
 _,_,body=api('/api/session',credentials={'Cookie':headers['Set-Cookie'].split(';')[0]})
 return {'Cookie':headers['Set-Cookie'].split(';')[0],'X-DMR-CSRF':body['csrf']}
def wait(fn):
 until=time.monotonic()+300
 while time.monotonic()<until:
  try:
   result=fn()
   if result:return result
  except (OSError,ValueError,http.client.HTTPException):pass
  time.sleep(1)
 raise RuntimeError('Update completion timed out')
def configs():return {p.name:hashlib.sha256(p.read_bytes()).digest() for p in Path('/etc/mmdvm-dmr').iterdir() if p.is_file() and not p.is_symlink()}
def users():
 with sqlite3.connect('file:/var/lib/dmr-dashboard/auth.sqlite?mode=ro',uri=True) as db:return db.execute('SELECT name,salt,password FROM users ORDER BY name').fetchall()
def invocations():return {u:subprocess.check_output(['systemctl','show',u,'--property=InvocationID','--value'],text=True).strip() for u in ('mmdvm-dmr-host','mmdvm-dmr-gateway')}
def runtime():
 root=Path('/usr/lib/dmr-updater');files=[p for p in root.rglob('*') if p.is_file() and '__pycache__' not in p.parts]+[Path('/usr/local/sbin/dmr-app-update')]
 return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
try:
 require('disposable_vm_only',Path('/etc/dmr-ui-selftest-image').is_file() and Path('/etc/dmr-release-package-selftest-image').is_file() and not Path('/etc/dmr-ui-overlay.json').exists())
 require('no_external_network',{p.name for p in Path('/sys/class/net').iterdir()}=={'lo'})
 sys.path.insert(0,'/opt/dmr-dashboard');from dmr_dashboard import update_bundle as bundle
 from dmr_dashboard.update_admin import runtime_ready
 account=json.load(sys.stdin);release=json.loads(Path('/var/lib/dmr-release-package-selftest/release.json').read_text());expected=release['bundle'];package=Path('/var/lib/dmr-release-package-selftest/application.zip')
 public,key_id,floor=bundle._load_trust(Path('/'))
 require('factory_public_identity_unchanged',key_id=='e38cd8eccd2912560b259bc4f6bacf4ee92780d1fdf66bf73e7a53746ef48dab' and floor==1)
 require('factory_independent_runtime_valid',runtime_ready(Path('/')))
 require('actual_release_archive_digest',hashlib.sha256(package.read_bytes()).hexdigest()==expected['archive_sha256'])
 verified=bundle.verify_bundle(package,public,floor)
 require('actual_signature_version_and_sequence',verified.manifest['key_id']==key_id and verified.manifest['version']==expected['version'] and verified.manifest['sequence']==expected['sequence']==2)
 require('baseline_is_preview13',api('/api/health')[2]['application_version']=='0.1.0-preview.13-dev')
 before_config=configs();before_users=users();before_native=invocations();before_runtime=runtime();credentials=login(account)
 staged=bundle.stage_bundle(package)
 require('real_signed_bundle_staged',staged['archive_sha256']==expected['archive_sha256'] and staged['installed'] is False)
 require('staging_preserves_config_and_accounts',configs()==before_config and users()==before_users)
 status,_,body=api('/api/updates/install',{'staged_id':staged['staged_id']},credentials)
 require('authenticated_http_install_queued',status==200 and body.get('ok') is True)
 def installed():
  path=Path('/var/lib/dmr-updates/last-result.json')
  if not path.is_file() or Path('/var/lib/dmr-updates/job.json').exists():return False
  result=json.loads(path.read_text());return result if result.get('installed') is True and result.get('staged_id')==staged['staged_id'] else False
 result=wait(installed)
 require('independent_systemd_install_completed',result['version']==expected['version'])
 require('new_version_http_health',api('/api/health')[2]['application_version']==expected['version'])
 require('old_login_session_cleared',api('/api/settings',credentials=credentials)[0]==401)
 login(account);require('same_administrator_credentials_preserved',users()==before_users)
 require('device_configuration_preserved',configs()==before_config)
 require('native_service_instances_preserved',invocations()==before_native)
 require('frozen_updater_unchanged',runtime()==before_runtime and runtime_ready(Path('/')))
 _,after_key,after_floor=bundle._load_trust(Path('/'))
 require('factory_key_preserved_sequence_committed',after_key==key_id and after_floor==2)
 require('no_pending_update_journals',not Path('/var/lib/dmr-updates/job.json').exists() and not Path('/var/lib/dmr-updates/pending.json').exists())
 installed_root=Path('/opt/dmr-dashboard')
 require('every_installed_file_matches_signed_payload',all(hashlib.sha256((installed_root/name).read_bytes()).hexdigest()==item['sha256'] for name,item in verified.manifest['files'].items()))
 require('diagnostic_unknown_fix_present',b"connection_evidence_unavailable" in (installed_root/'dmr_dashboard/diagnostics.py').read_bytes())
 suite=subprocess.run(['/opt/dmr-oled-venv/bin/python3','-B','-m','unittest','discover','-s','/var/lib/dmr-release-package-selftest/source/dashboard/tests','-v'],env={**os.environ,'PYTHONPATH':'/opt/dmr-dashboard'},capture_output=True,text=True,timeout=1200)
 log=suite.stdout+suite.stderr;Path('/var/lib/dmr-release-package-selftest/application-tests.log').write_text(log)
 match=re.search(r'Ran (\d+) tests',log)
 require('installed_full_application_tests_no_skips',suite.returncode==0 and match is not None and int(match[1])==214 and 'skipped' not in log.lower())
 require('full_tests_preserve_configuration_and_accounts',configs()==before_config and users()==before_users)
 require('full_tests_preserve_native_instances_and_updater',invocations()==before_native and runtime()==before_runtime)
 encoded=base64.b64encode(log.encode()).decode()
 for i in range(0,len(encoded),3000):print('DMR_RELEASE_TEST_LOG='+str(i//3000)+':'+encoded[i:i+3000],flush=True)

 details={'version':expected['version'],'sequence':2,'archive_sha256':expected['archive_sha256'],'installed_files':len(verified.manifest['files']),'application_tests':214,'application_tests_skipped':0,'application_test_log_sha256':hashlib.sha256(log.encode()).hexdigest(),'factory_key_id':key_id,'actual_release_signature':True,'test_signing_key_used':False,'network_download_tested':False,'physical_pi_changed':False,'scope':'Actual formal signed ZIP staged locally, installed via authenticated HTTP and independent systemd updater in disposable ARM64 VM; production trust retained, no RF or external network.'}
except Exception as error:checks['completed_without_exception']=False;details['error']=type(error).__name__+': '+str(error)
report={'passed':bool(checks) and all(checks.values()),'checks':checks,'details':details};print('DMR_RELEASE_PACKAGE_SELFTEST='+json.dumps(report),flush=True);raise SystemExit(0 if report['passed'] else 1)
