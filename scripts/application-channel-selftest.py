#!/usr/bin/python3
"""Actual HTTPS/systemd download chain in a disposable, networkless VM only."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time

checks={};details={};staged=None

def require(name,value):
    checks[name]=bool(value)
    if not value:raise RuntimeError(name)

def main():
    global staged
    require('disposable_vm_only',os.geteuid()==0 and Path('/etc/dmr-channel-selftest-image').is_file() and Path('/etc/dmr-ui-selftest-image').is_file() and not Path('/sys/class/net/eth0').exists())
    identifier=sys.argv[1];current='--current' in sys.argv[2:]
    index_mode='--index-signing-key' in sys.argv[2:]
    signing_key=Path(sys.argv[sys.argv.index('--index-signing-key')+1]) if index_mode else None
    if index_mode:
        require('index_vm_marker',Path('/etc/dmr-index-selftest-image').is_file())
        sys.path.insert(0,'/opt/dmr-dashboard')
        from dmr_dashboard import release_index
        from dmr_dashboard.update_bundle import _read_regular
        require('private_test_key_only',_read_regular(signing_key,4096,trusted=True,secret=True).startswith(b'-----BEGIN PRIVATE KEY-----'))
    require('fixed_stage_id',re.fullmatch('[0-9a-f]{32}',identifier) is not None)
    account=json.loads(sys.stdin.read(4096));require('synthetic_account',account.get('username')=='ui_selftest')
    spec=importlib.util.spec_from_file_location('integration','/usr/local/lib/dmr-application-update-selftest.py')
    integration=importlib.util.module_from_spec(spec);spec.loader.exec_module(integration)
    run=integration.run;wait=integration.wait;api=integration.api;login=integration.login
    # TCG plus directsync is much slower than a physical Pi; retain the
    # shipped timeout in metadata and relax it only in this guarded VM.
    original=run(['systemctl','show','dmr-app-fetch.service','--property=TimeoutStartUSec','--value']).stdout.strip()
    override=Path('/run/systemd/system/dmr-app-fetch.service.d/tcg-selftest.conf')
    override.parent.mkdir(parents=True,exist_ok=True)
    override.write_text('[Service]\nTimeoutStartSec=15min\n')
    run(['systemctl','daemon-reload'])
    details['tcg_fetch_timeout']={'shipped':original,'test_only':'15min'}
    require('native_services_inactive',run(['systemctl','show','mmdvm-dmr-host.service','mmdvm-dmr-gateway.service','--property=ActiveState','--value']).stdout.split()==['inactive','inactive'])
    managed=('dmr-control.service','dmr-dashboard.service','dmr-oled.service')
    def invocations():return run(['systemctl','show',*managed,'--property=InvocationID','--value']).stdout
    before=invocations();settings=integration.settings();users=integration.users()
    credentials=login(account);base=Path('/var/lib/dmr-updates')
    package=base/'staging'/identifier/'.archive.zip';payload=package.read_bytes()
    index_body=b'';index_generation=0
    cert=Path('/usr/local/share/ca-certificates/dmr-channel-selftest.crt')
    require('no_previous_test_ca',not cert.exists())
    servers=[];threads=[];hits=[];plain_hits=[];arrived=threading.Event();release=threading.Event()
    with tempfile.TemporaryDirectory(prefix='dmr-channel-vm-') as directory:
        work=Path(directory);private=work/'tls.key';public=work/'tls.crt'
        run(['/usr/bin/openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(private),'-out',str(public),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost'])
        class Plain(BaseHTTPRequestHandler):
            def do_GET(s):plain_hits.append(s.path);s.send_response(200);s.end_headers()
            def log_message(self,*args):pass
        plain=ThreadingHTTPServer(('127.0.0.1',0),Plain);servers.append(plain)
        class Secure(BaseHTTPRequestHandler):
            def do_GET(s):
                hits.append(s.path)
                if s.path=='/redirect':s.send_response(302);s.send_header('Location','http://127.0.0.1:'+str(plain.server_port)+'/downgrade');s.end_headers();return
                body=index_body if s.path=='/index' else b'INVALID SIGNED ARCHIVE' if s.path=='/bad' else payload
                if s.path=='/slow':arrived.set();release.wait(60)
                s.send_response(200);s.send_header('Content-Length',str(len(body)));s.end_headers();s.wfile.write(body)
            def log_message(self,*args):pass
        secure=ThreadingHTTPServer(('127.0.0.1',0),Secure);servers.append(secure)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(str(public),str(private));secure.socket=context.wrap_socket(secure.socket,server_side=True)
        cert.write_bytes(public.read_bytes());cert.chmod(0o644)
        try:
            run(['/usr/sbin/update-ca-certificates'],timeout=90)
            for server in servers:
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();threads.append(thread)
            channel=Path('/etc/dmr-updates/channel.json')
            bootstrap=json.loads(Path('/etc/dmr-updates/bootstrap.json').read_text())
            if index_mode:
                factory=json.loads(Path('/usr/lib/dmr-updater/runtime.json').read_text()).get('release_trust',{})
                require('temporary_identity_differs_from_factory',bootstrap['key_id']!=factory.get('key_id'))
            def configure(path):
                nonlocal index_body,index_generation
                origin='https://localhost:'+str(secure.server_port)
                field='bundle_url';url=origin+path
                if index_mode:
                    index_generation+=1;output=work/('index-'+str(index_generation)+'.json')
                    target='/package' if path in ('/bad-index-signature','/expired-index') else path
                    release_index.build_index(package,signing_key,output,origin+target,'preview',now=int(time.time())-31*24*3600 if path=='/expired-index' else None)
                    index_body=output.read_bytes()
                    if path=='/bad-index-signature':
                        envelope=json.loads(index_body);envelope['signature']=base64.b64encode(b'x'*64).decode();index_body=json.dumps(envelope).encode()
                    field='index_url';url=origin+'/index'
                channel.write_text(json.dumps({'schema':1,'product':bootstrap['product'],'name':'preview','key_id':bootstrap['key_id'],field:url}));channel.chmod(0o600)
            def props():
                text=run(['systemctl','show','dmr-app-fetch.service','--property=LoadState,ActiveState,Result,Job,ExecMainStartTimestampMonotonic']).stdout
                return dict(line.split('=',1) for line in text.splitlines() if '=' in line)
            def submit(path):
                configure(path)
                result_path=base/'fetch-result.json'
                info=result_path.stat() if result_path.exists() else None
                previous=(info.st_ino,info.st_mtime_ns) if info else None
                code,_,result=api('/api/updates/fetch',{},credentials)
                require('http_submission_'+path.strip('/'),code==200 and result.get('accepted') is True)
                return previous
            def finish(previous):
                def done():
                    value=props()
                    path=base/'fetch-result.json'
                    info=path.stat() if path.exists() else None
                    identity=(info.st_ino,info.st_mtime_ns) if info else None
                    return value if identity is not None and identity!=previous and value.get('ActiveState') in ('inactive','failed') and (value.get('Job') or '0').split(' ',1)[0]=='0' else None
                return wait(done,960)
            configure('/package')
            code,_,info=api('/api/updates',credentials=credentials)
            require('actual_download_unit_ready',code==200 and info.get('can_fetch') is True and props().get('LoadState')=='loaded')
            if not current:
                previous=submit('/slow');require('https_request_observed',arrived.wait(60))
                try:
                    code,_,info=api('/api/updates',credentials=credentials)
                    require('download_status_visible',code==200 and info.get('fetch_state')=='downloading' and not info.get('can_install'))
                    require('configuration_reads_available',api('/api/settings',credentials=credentials)[0]==200)
                    require('configuration_writes_excluded',api('/api/settings',{},credentials)[0] in (400,503))
                    require('install_excluded',api('/api/updates/install',{'staged_id':identifier},credentials)[0] in (400,503))
                finally:release.set()
                require('actual_https_download_succeeded',finish(previous).get('Result')=='success')
                failures=('/bad','/redirect','/bad-index-signature','/expired-index') if index_mode else ('/bad','/redirect')
                for path in failures:
                    previous_payload_hits=len([p for p in hits if p!='/index'])
                    previous=submit(path);value=finish(previous)
                    record=json.loads((base/'fetch-result.json').read_text())
                    require('rejected_'+path.strip('/'),value.get('Result')!='success' and record=={'schema':1,'ok':False})
                    if path in ('/bad-index-signature','/expired-index'):require('no_payload_request_'+path.strip('/'),len([p for p in hits if p!='/index'])==previous_payload_hits)
                    time.sleep(1) # pace deliberate failures under the normal unit start limit
                require('no_plain_http_request',not plain_hits)
            previous=submit('/package');require('final_download_unit_success',finish(previous).get('Result')=='success')
            record=json.loads((base/'fetch-result.json').read_text())
            if current:
                require('installed_sequence_reports_no_update',record.get('ok') is True and record.get('no_update') is True and 'staged_id' not in record)
                if index_mode:require('current_index_skips_payload_download',hits==['/index'])
            else:
                staged=record.get('staged_id');require('verified_payload_staged',record.get('ok') is True and isinstance(staged,str) and (base/'staging'/staged/'.archive.zip').is_file())
            code,_,info=api('/api/updates',credentials=credentials)
            require('sanitized_http_result',code==200 and info.get('fetch_result')=={k:v for k,v in record.items() if k!='schema'} and 'https://' not in json.dumps(info))
            require('downloads_do_not_restart_applications',before==invocations())
            require('downloads_preserve_accounts_and_settings',settings==integration.settings() and users==integration.users())
            if index_mode:
                seen=json.loads((base/'index-preview.json').read_text());require('highest_seen_index_persisted',seen.get('sequence')==1 and seen.get('archive_sha256')==hashlib.sha256(payload).hexdigest())
            details.update(signed_index_mode=index_mode,test_signing_key_only=True,real_systemd=True,real_https=True,actual_default_ca_validation=True,no_external_network=True,installed_sequence_check=current,download_requests=len(hits),physical_power_cut=False)
        finally:
            release.set()
            for server,thread in zip(servers,threads):server.shutdown()
            for server in servers:server.server_close()
            for thread in threads:thread.join(timeout=5)
            cert.unlink(missing_ok=True);run(['/usr/sbin/update-ca-certificates'],timeout=90)

if __name__=='__main__':
    try:main()
    except Exception as error:checks['completed_without_exception']=False;details['error']=type(error).__name__+': '+str(error)
    record={'checks':checks,'details':details,'staged_id':staged,'passed':bool(checks) and all(checks.values())}
    print('DMR_CHANNEL_SELFTEST='+json.dumps(record),flush=True)
    raise SystemExit(0 if record['passed'] else 1)
