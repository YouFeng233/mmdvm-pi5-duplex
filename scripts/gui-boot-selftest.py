#!/usr/bin/python3
"""Actual ARM64 GUI test in an isolated QEMU overlay; never a production service."""
import base64, hashlib, http.client, json, os, platform, pty, pwd, secrets, shlex, signal, socket, struct, subprocess, time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

if Path('/var/lib/dmr-update-reboot-selftest/expected.json').is_file():
    resumed=subprocess.run(['/usr/bin/python3','-B','/usr/local/lib/dmr-application-update-reboot-selftest.py'])
    raise SystemExit(resumed.returncode)

checks={}; details={}; desktop=None; client=None; fake_uart=None

def stage(name):print('DMR_GUI_STAGE='+name,flush=True)

def wait_for(fn, seconds=120):
    until=time.monotonic()+seconds
    error=None
    while time.monotonic()<until:
        try:
            value=fn()
            if value: return value
        except Exception as exc: error=exc
        time.sleep(1)
    raise RuntimeError('Condition timed out: '+str(error))

def http_json(url):
    with urlopen(url,timeout=4) as response: return json.load(response)

class Devtools:
    def __init__(self,url):
        u=urlsplit(url); self.sock=socket.create_connection((u.hostname,u.port),timeout=60);self.counter=0
        key=base64.b64encode(secrets.token_bytes(16)).decode()
        request=f'GET {u.path} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n'
        self.sock.sendall(request.encode()); header=b''
        while not header.endswith(b'\r\n\r\n'):header+=self.sock.recv(1)
        assert b' 101 ' in header.split(b'\r\n',1)[0],header[:200]
    def read(self,n):
        data=b''
        while len(data)<n:
            part=self.sock.recv(n-len(data))
            if not part:raise EOFError('Devtools socket closed')
            data+=part
        return data
    def send(self,obj):
        data=json.dumps(obj).encode();mask=secrets.token_bytes(4);n=len(data)
        header=bytes([0x81,0x80|n]) if n<126 else (bytes([0x81,0xfe])+struct.pack('!H',n) if n<65536 else bytes([0x81,0xff])+struct.pack('!Q',n))
        self.sock.sendall(header+mask+bytes(b^mask[i%4] for i,b in enumerate(data)))
    def call(self,method,params=None):
        self.counter+=1; wanted=self.counter
        self.send({'id':wanted,'method':method,'params':params or {}})
        while True:
            a,b=self.read(2);n=b&127
            if n==126:n=struct.unpack('!H',self.read(2))[0]
            elif n==127:n=struct.unpack('!Q',self.read(8))[0]
            mask=self.read(4) if b&128 else None; data=self.read(n)
            if mask:data=bytes(v^mask[i%4] for i,v in enumerate(data))
            if a&15==8:raise EOFError('Devtools closed')
            if a&15!=1:continue
            value=json.loads(data)
            if value.get('id')==wanted:
                if 'error' in value:raise RuntimeError(str(value['error']))
                return value.get('result',{})
    def evaluate(self,expression):
        r=self.call('Runtime.evaluate',{'expression':expression,'awaitPromise':True,'returnByValue':True})
        if 'exceptionDetails' in r:raise RuntimeError(str(r['exceptionDetails']))
        return r.get('result',{}).get('value')
    def close(self):self.sock.close()

def ready_browser(seconds=600):
    until=time.monotonic()+seconds
    last_error=None
    while time.monotonic()<until:
        client=None
        try:
            page=get_page()
            if page:
                client=Devtools(page['webSocketDebuggerUrl'])
                ready=client.evaluate('location.href === "http://127.0.0.1:8080/screen" && document.readyState === "complete" && !!document.querySelector("#network") && document.documentElement.dataset.dmrReady === "1"')
                if ready:return page,client
        except Exception as error:last_error=error
        if client:client.close()
        time.sleep(1)
    raise RuntimeError('Browser did not render the local dashboard: '+str(last_error))

def browser_processes():
    found=[]
    for path in Path('/proc').iterdir():
        if not path.name.isdigit():continue
        try:
            args=shlex.split((path/'cmdline').read_bytes().decode(errors='replace').replace('\0',' '))
            if '--remote-debugging-port=9222' in args and not any(a.startswith('--type=') for a in args):
                found.append((int(path.name),args,path.stat().st_uid))
        except (OSError,ValueError):pass
    return found

def get_page():
    pages=http_json('http://127.0.0.1:9222/json/list')
    return next((p for p in pages if p.get('type')=='page' and p.get('url','').startswith('http://127.0.0.1:8080/')),None)

def screenshot(client,name):
    png=base64.b64decode(client.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})['data'])
    assert png[:8]==b'\x89PNG\r\n\x1a\n'
    encoded=base64.b64encode(png).decode()
    for i in range(0,len(encoded),3000):print(f'DMR_GUI_PNG={name}:{i//3000}:{encoded[i:i+3000]}',flush=True)
    details[name]={'bytes':len(png),'sha256':hashlib.sha256(png).hexdigest()}

try:
    assert Path('/etc/dmr-ui-selftest-image').exists(),'Refusing to change a production image'
    image_manifest=json.loads(Path('/etc/dmr-image.json').read_text())
    if image_manifest.get('system_upgrade'):
        expected=image_manifest['system_upgrade']['boot_kernel_versions']['kernel8.img']
        checks['running_candidate_kernel']=platform.release()==expected
        checks['matching_kernel_modules_installed']=Path('/lib/modules',platform.release()).is_dir()
        details['kernel']={'running':platform.release(),'expected':expected}
        versions={}
        statuses={}
        for label,command in [('MMDVM-Host',['/usr/local/bin/MMDVM-Host','--version']),('DMRGateway',['/usr/local/bin/DMRGateway','--version']),('Tailscale',['tailscale','version']),('Cloudflared',['cloudflared','--version'])]:
            probe=subprocess.run(command,capture_output=True,text=True,timeout=60)
            statuses[label]=probe.returncode==0
            versions[label]=(probe.stdout+probe.stderr).strip()[:1000]
        checks['core_binaries_execute_after_upgrade']=statuses['MMDVM-Host'] and statuses['DMRGateway']
        checks['updated_remote_tools_execute']=statuses['Tailscale'] and statuses['Cloudflared']
        details['installed_tool_versions']=versions
    stage('testing_pinned_oled_runtime')
    oled_runtime=json.loads(subprocess.check_output(['/opt/dmr-oled-venv/bin/python3','-c',"import importlib.metadata,json;from luma.oled import device;print(json.dumps({'versions':{n:importlib.metadata.version(n) for n in ['luma.oled','luma.core']},'drivers':all(hasattr(device,n) for n in ['ssd1306','ssd1309','sh1106','sh1107','ssd1327','ssd1315'])}))"],text=True))
    checks['pinned_oled_driver_versions']=oled_runtime['versions']=={'luma.oled':'3.16.0','luma.core':'2.6.0'} and oled_runtime['drivers']
    details['oled_runtime']=oled_runtime
    checks['oled_service_uses_pinned_runtime']='/opt/dmr-oled-venv/bin/python3' in subprocess.check_output(['systemctl','show','dmr-oled.service','--property=ExecStart','--value'],text=True)
    wait_for(lambda:Path('/run/dmr-oled/status.json').exists(),60)
    checks['factory_oled_stays_off']=json.loads(Path('/run/dmr-oled/status.json').read_text()).get('state')=='disabled' and not Path('/etc/mmdvm-dmr/OLED.json').exists()
    stage('waiting_for_dashboard')
    checks['dashboard_http']=bool(wait_for(lambda:http_json('http://127.0.0.1:8080/api/state')))
    image_revision=json.loads(Path('/etc/dmr-image.json').read_text())['revision'].removeprefix('v')
    overlay_path=Path('/etc/dmr-ui-overlay.json')
    expected_revision=image_revision;revision_check='dashboard_matches_image_revision'
    if overlay_path.exists():
        overlay=json.loads(overlay_path.read_text())
        assert type(overlay.get('schema')) is int and overlay['schema']==1 and set(overlay)=={'schema','dashboard_version','source_sha256','base_revision'},'Invalid source overlay metadata'
        assert overlay['base_revision'].removeprefix('v')==image_revision,'Source overlay baseline mismatch'
        assert hashlib.sha256(Path('/opt/dmr-dashboard/dmr_dashboard/__init__.py').read_bytes()).hexdigest()==overlay['source_sha256'],'Source overlay identity mismatch'
        expected_revision=overlay['dashboard_version'];revision_check='dashboard_matches_overlay_source_revision'
    details['application_revision_scope']={'base_image_revision':image_revision,'expected_dashboard_version':expected_revision,'source_overlay':overlay_path.exists(),'release_image_code_preserved':not overlay_path.exists()}
    checks[revision_check]=bool(wait_for(lambda:http_json('http://127.0.0.1:8080/api/state').get('system',{}).get('dashboard_version')==expected_revision,60))
    if Path('/usr/local/sbin/dmr-update-plan').is_file():
        stage('testing_installed_read_only_update_plan')
        watched=('mmdvm-dmr-host','mmdvm-dmr-gateway','dmr-dashboard','dmr-control','dmr-oled')
        def planning_invocations():return {u:subprocess.check_output(['systemctl','show',u,'--property=InvocationID','--value'],text=True).strip() for u in watched}
        before_planning=planning_invocations()
        planning=json.loads(subprocess.check_output(['/usr/local/sbin/dmr-update-plan'],text=True,timeout=30))
        checks['installed_update_plan_reports_current_version']=planning['application_version']==expected_revision and planning['read_only'] and not planning['update_applied']
        checks['installed_update_plan_verifies_runtime_and_trust']=all(planning['application_update'][name] is True for name in ('implemented','runtime_ready','trust_ready','channel_ready'))
        checks['installed_update_plan_does_not_invent_service_readiness']=planning['application_update']['service_readiness_checked'] is False and planning['application_update']['can_install'] is None
        checks['installed_update_plan_preserves_service_instances']=planning_invocations()==before_planning
    headless=Path('/etc/dmr-headless-image').exists()
    admin=pwd.getpwuid(1000)
    if headless:
        stage('testing_preset_account_and_ssh')
        checks['preset_system_account']=admin.pw_name=='pi-star' and admin.pw_dir=='/home/pi-star' and admin.pw_shell=='/bin/bash'
        checks['os_wizard_absent']=not Path('/etc/xdg/autostart/piwiz.desktop').exists()
        checks['ssh_enabled']=subprocess.check_output(['systemctl','is-enabled','ssh.service'],text=True).strip()=='enabled'
        subprocess.run(['systemctl','start','ssh.service'],check=True,timeout=60)
        key=Path('/etc/ssh/ssh_host_ed25519_key.pub').read_text().split()
        known=Path('/run/dmr-ui-known-hosts');known.write_text('127.0.0.1 '+key[0]+' '+key[1]+'\n')
        ask=Path('/usr/local/lib/dmr-ui-test-askpass');ask.write_text('#!/bin/sh\nprintf "%s\\n" raspberry\n');ask.chmod(0o700)
        auth_env={**os.environ,'SSH_ASKPASS':str(ask),'SSH_ASKPASS_REQUIRE':'force','DISPLAY':':0'}
        probe=subprocess.run(['ssh','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known),'-o','HostKeyAlgorithms=ssh-ed25519','-o','PreferredAuthentications=password','-o','PubkeyAuthentication=no','-o','NumberOfPasswordPrompts=1','-o','ConnectTimeout=10','pi-star@127.0.0.1','id -un'],env=auth_env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=45)
        checks['ssh_password_login']=probe.returncode==0 and probe.stdout.strip()=='pi-star'
        if not checks['ssh_password_login']:details['ssh_error']=probe.stderr[-1000:]
        ask.unlink()
        ssh_policy=subprocess.check_output(['sshd','-T','-C','user=pi-star,addr=192.168.214.10,host=dmr-pi5'],text=True)
        checks['ssh_root_login_disabled']='permitrootlogin no' in ssh_policy
        checks['ssh_private_source_policy']='allowusers pi-star@192.168.0.0/16' in ssh_policy
        conn=http.client.HTTPConnection('127.0.0.1',80,timeout=10)
        conn.request('POST','/api/logout','{}',{'Host':'192.168.214.99','Origin':'http://192.168.214.99','Content-Type':'application/json','X-DMR-LAN-Client':'8.8.8.8'})
        response=conn.getresponse();response.read();checks['nginx_lan_proxy_overwrites_spoofed_header']=response.status==401;conn.close()
        os_shadow_before=subprocess.check_output(['getent','shadow','pi-star'])
    else:
        subprocess.run(['usermod','--shell','/bin/bash',admin.pw_name],check=True)
        subprocess.run(['passwd','--lock',admin.pw_name],check=True,capture_output=True)
        Path('/etc/xdg/autostart/piwiz.desktop').unlink(missing_ok=True)
    subprocess.run(['/usr/local/sbin/dmr-desktop-setup'],check=True,timeout=60)
    checks['desktop_setup_ready']=Path('/var/lib/dmr-desktop/ready').exists()
    user=pwd.getpwnam('dmr-screen');runtime=Path('/run/dmr-ui-test-runtime')
    runtime.mkdir(mode=0o700,exist_ok=True);os.chown(runtime,user.pw_uid,user.pw_gid)
    env={'HOME':user.pw_dir,'XDG_RUNTIME_DIR':str(runtime),'XDG_SESSION_TYPE':'wayland','XDG_CURRENT_DESKTOP':'LXDE-pi:labwc','XDG_SESSION_DESKTOP':'rpd-labwc','WLR_BACKENDS':'headless','WLR_RENDERER':'pixman','WLR_HEADLESS_OUTPUTS':'1','WAYLAND_DISPLAY':'wayland-0','PATH':'/usr/local/bin:/usr/bin:/bin'}
    usercmd=['runuser','-u','dmr-screen','--','env']+[k+'='+v for k,v in env.items()]
    log=open('/run/dmr-ui-desktop.log','wb')
    stage('starting_wayland_desktop')
    desktop=subprocess.Popen(usercmd+['dbus-run-session','--','/usr/bin/labwc-pi'],stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    checks['wayland_socket']=bool(wait_for(lambda:(runtime/'wayland-0').is_socket(),120))
    changed=subprocess.run(usercmd+['wlr-randr','--output','HEADLESS-1','--custom-mode','800x480'],capture_output=True,text=True,timeout=60)
    checks['headless_output_800x480']=changed.returncode==0
    details['output_command_error']=changed.stderr[-1000:]
    stage('waiting_for_autostart_browser')
    page,client=ready_browser(600)
    checks['xdg_autostart_opened_dashboard']=client.evaluate('location.href === "http://127.0.0.1:8080/screen" && !!document.querySelector("#network")')
    checks['supervisor_observed_ready']=bool(wait_for(lambda:'[dmr-kiosk] Dashboard is ready' in Path('/run/dmr-ui-desktop.log').read_text(errors='replace'),60))
    stage('waiting_for_dashboard_document')
    wait_for(lambda:client.evaluate('location.href !== "about:blank" && document.readyState === "complete"'),180)
    details['loaded_document']=client.evaluate('({url:location.href,title:document.title,body:document.body?.innerText.slice(0,2000),hasNetwork:!!document.querySelector("#network")})')
    print('DMR_GUI_DOCUMENT='+json.dumps(details['loaded_document']),flush=True)
    assert details['loaded_document']['hasNetwork'], 'Browser loaded a document without dashboard elements'
    wait_for(lambda:client.evaluate('!document.querySelector("#network").textContent.includes("正在连接")'),180)
    metrics=client.evaluate('({width:innerWidth,height:innerHeight,bodyWidth:document.documentElement.scrollWidth,bodyHeight:document.documentElement.scrollHeight,slots:document.querySelectorAll(".slot").length,ids:[...document.querySelectorAll(".dmr-id")].every(x=>x.textContent.includes("DMR ID")),title:document.title,userAgent:navigator.userAgent,demoHidden:document.querySelector("#demo").hidden})')
    details['page']=metrics
    checks['actual_kiosk_viewport']=metrics['width']==800 and metrics['height']==480
    checks['two_slots_and_dmr_ids']=metrics['slots']==2 and metrics['ids']
    checks['no_page_overflow']=metrics['bodyWidth']<=800 and metrics['bodyHeight']<=480
    checks['no_demo_data']=metrics['demoHidden'] and not http_json('http://127.0.0.1:8080/api/state')['demo']
    processes=browser_processes();assert len(processes)==1,processes
    pid,args,uid=processes[0]
    checks['browser_runs_as_screen_user']=uid==user.pw_uid and uid!=0
    checks['kiosk_flags_preserved']=all(x in args for x in ('--kiosk','--guest','--no-first-run'))
    checks['runtime_profile_private']=Path(runtime/'dmr-kiosk-profile').is_dir() and Path(runtime/'dmr-kiosk-profile').stat().st_uid==user.pw_uid and Path(runtime/'dmr-kiosk-profile').stat().st_mode&0o777==0o700
    checks['guest_skips_keyring']='--guest' in args and '--password-store=basic' in args
    checks['no_sandbox_bypass']='--no-sandbox' not in args and '--disable-setuid-sandbox' not in args
    with Path(f'/proc/{pid}/exe').open('rb') as executable:elf=executable.read(20)
    checks['native_arm64_browser']=elf[:4]==b'\x7fELF' and struct.unpack_from('<H',elf,18)[0]==183
    renderer_sandbox=[]
    for p in Path('/proc').iterdir():
        try:
            if p.stat().st_uid==user.pw_uid and '--type=renderer' in shlex.split((p/'cmdline').read_bytes().decode(errors='replace').replace('\0',' ')):
                status=(p/'status').read_text();renderer_sandbox.append('Seccomp:\t2' in status and 'NoNewPrivs:\t1' in status)
        except OSError:pass
    checks['renderer_seccomp']=bool(renderer_sandbox) and all(renderer_sandbox)
    stage('dashboard_rendered')
    if not headless:screenshot(client,'caller-800x480')
    second=subprocess.run(usercmd+['/usr/local/bin/dmr-kiosk'],timeout=15)
    checks['kiosk_singleton']=second.returncode==0 and len(browser_processes())==1
    checks['screen_does_not_redirect_to_setup']=client.evaluate('location.pathname === "/screen" && !document.querySelector("dialog")')
    checks['bundled_body_font_loaded']=client.evaluate('(async()=>{await document.fonts.ready;return [...document.fonts].some(f=>f.family.includes("Source Sans Pro") && f.status === "loaded") && getComputedStyle(document.body).fontFamily.includes("Source Sans Pro")})()')
    if headless:screenshot(client,'caller-800x480')
    checks['bundled_caller_font_loaded']=client.evaluate('(async()=>{await document.fonts.ready;return [...document.fonts].some(f=>f.family === "Inconsolata" && f.status === "loaded")})()')
    checks['screen_presentation']=client.evaluate('document.body.classList.contains("screen") && parseFloat(getComputedStyle(document.querySelector(".callsign")).fontSize)>=48')
    client.evaluate('document.querySelector(".view-switch").click();true')
    checks['first_visit_opens_web_account_guide']=bool(wait_for(lambda:client.evaluate('location.pathname === "/setup" && document.querySelector("#login-submit")?.textContent.includes("创建")'),60))
    checks['settings_page_has_no_modal']=client.evaluate('!document.querySelector("dialog") && !!document.querySelector("#settings-form")')
    if headless:screenshot(client,'first-visit-account-guide')
    stage('testing_browser_authentication')
    password=secrets.token_urlsafe(32)
    client.evaluate('document.querySelector("#username").value="ui_selftest";document.querySelector("#password").value='+json.dumps(password)+';document.querySelector("#login-form").requestSubmit();true')
    checks['browser_bootstrap_and_login']=bool(wait_for(lambda:client.evaluate('!document.querySelector("#admin-content").hidden && !document.querySelector("#save-settings").disabled'),120))
    if headless:checks['web_account_does_not_change_os_password']=subprocess.check_output(['getent','shadow','pi-star'])==os_shadow_before
    stage('testing_first_run_network_step')
    checks['wizard_network_after_account']=bool(wait_for(lambda:client.evaluate('document.documentElement.dataset.setupStep === "network"'),60))
    checks['wizard_country_initially_unset']=client.evaluate('document.querySelector("#wifi-country").value === ""')
    client.evaluate('var mode=document.querySelector("#setup-network-mode");mode.value="wifi";mode.dispatchEvent(new Event("change"));document.querySelector("#setup-next").click();true')
    checks['wizard_requires_manual_wifi_region']=client.evaluate('document.documentElement.dataset.setupStep === "network" && document.querySelector("#setup-error").textContent.includes("国家")')
    client.evaluate('const country=document.querySelector("#wifi-country");country.value="AU";document.querySelector("#setup-next").click();true')
    checks['wizard_does_not_enable_wifi_implicitly']=client.evaluate('document.documentElement.dataset.setupStep === "network" && document.querySelector("#setup-error").textContent.includes("应用")') and not Path('/etc/mmdvm-dmr/WifiCountry.json').exists()
    client.evaluate('var mode=document.querySelector("#setup-network-mode");mode.value="wired";mode.dispatchEvent(new Event("change"));document.querySelector("#setup-next").click();true')
    checks['wizard_wired_skips_wifi']=client.evaluate('document.documentElement.dataset.setupStep === "radio" && document.querySelector("#wifi-section").hidden && !document.querySelector("#settings-form").hidden') and not Path('/etc/mmdvm-dmr/WifiCountry.json').exists()
    stage('testing_real_settings_and_timezone_apply')
    assert not Path('/dev/ttyAMA99').exists() and not Path('/dev/ttyAMA99').is_symlink()
    fake_uart=pty.openpty()
    uart_user=pwd.getpwnam('mmdvm')
    os.chown(os.ttyname(fake_uart[1]),uart_user.pw_uid,uart_user.pw_gid)
    os.chmod(os.ttyname(fake_uart[1]),0o660)
    Path('/dev/ttyAMA99').symlink_to(os.ttyname(fake_uart[1]))
    details['uart_fixture']='A private PTY with no modem responder; no RF or physical UART is accessed.'
    values={'callsign':'N0CALL','dmr_id':'1','essid':'0','rx_frequency':'434.755','tx_frequency':'439.755','color_code':'1','uart_port':'/dev/ttyAMA99','uart_speed':'115200','master':'example.invalid','master_port':'62031','timezone':'Asia/Shanghai'}
    expression='const f=document.querySelector("#settings-form");const v='+json.dumps(values)+';for(const [k,x] of Object.entries(v))f.elements[k].value=x;f.elements.slot1.checked=true;f.elements.slot2.checked=true;f.elements.network_enabled.checked=false;f.requestSubmit();true'
    client.evaluate(expression)
    status=wait_for(lambda:client.evaluate('!document.querySelector("#save-settings").disabled && ({error:document.querySelector("#settings-error").textContent,status:document.querySelector("#settings-status").textContent})'),120)
    details['settings_result']=status
    checks['browser_settings_applied']=not status['error'] and Path('/etc/mmdvm-dmr/configured').exists()
    checks['wizard_save_opens_completion']=bool(wait_for(lambda:client.evaluate('document.documentElement.dataset.setupStep === "done" && !document.querySelector("#setup-done").hidden'),60))
    checks['privacy_controls_hidden_in_setup']=client.evaluate('document.querySelector("#privacy-section").hidden')
    checks['timezone_applied']=subprocess.check_output(['timedatectl','show','--property=Timezone','--value'],text=True).strip()=='Asia/Shanghai'
    checks['timezone_in_settings_form']=bool(wait_for(lambda:client.evaluate('document.querySelector("#settings-form").elements.timezone.value === "Asia/Shanghai" && ["/settings","/setup"].includes(location.pathname)'),60))
    checks['private_settings_permissions']=Path('/etc/mmdvm-dmr/settings.json').stat().st_mode&0o777==0o600
    stage('testing_rf_whitelist_in_full_image')
    client.call('Page.navigate',{'url':'http://127.0.0.1:8080/settings'})
    wait_for(lambda:client.evaluate('location.pathname === "/settings" && !document.querySelector("#save-settings").disabled'),60)
    checks['whitelist_default_off']=client.evaluate('!document.querySelector("[name=rf_whitelist_enabled]").checked')
    checks['oled_size_and_new_models_in_full_image']=client.evaluate('document.querySelector("[name=oled_model]").options.length === 8 && document.querySelector("[name=oled_model]").textContent.includes("英寸") && !!document.querySelector("option[value=sh1107_128x128]") && !!document.querySelector("option[value=ssd1327_128x128]") && !!document.querySelector("option[value=ssd1315_128x64]")')
    checks['oled_pixel_shift_default_on_in_full_image']=client.evaluate('document.querySelector("[name=oled_pixel_shift]").checked')
    if json.loads(Path('/etc/dmr-image.json').read_text())['build'].get('experimental_rf_privacy') is True:
        stage('testing_factory_privacy_defaults_in_full_image')
        privacy=wait_for(lambda:client.evaluate('(async()=>{const r=await fetch("/api/privacy");if(!r.ok)return null;return await r.json()})()'),60)
        checks['privacy_default_off_without_saved_key']=privacy['enabled'] is False and privacy['key_present'] is False and privacy['key_valid'] is False and privacy['recovery_required'] is False
        checks['privacy_backend_detects_native_capability']=privacy['capable'] is True and privacy['experimental'] is True and privacy['algorithm']=='dmra-aes256'
        checks['privacy_controls_ready_with_empty_key']=bool(wait_for(lambda:client.evaluate('!document.querySelector("#privacy-section").hidden && !document.querySelector("#privacy-fields").disabled && !document.querySelector("#privacy-enabled").checked && document.querySelector("#privacy-key").value === ""'),60))
        checks['factory_has_no_privacy_key_policy_or_journal']=all(not os.path.lexists('/etc/mmdvm-dmr/'+name) for name in ('RFPrivacy.key','Privacy.json','.RFPrivacy.pending')) and not os.path.lexists('/var/lib/mmdvm-dmr/privacy')
        checks['normal_radio_save_does_not_enable_privacy']='PrivacyEnable=' not in Path('/etc/mmdvm-dmr/Host.ini').read_text()
        native=json.loads(subprocess.check_output(['/usr/local/bin/MMDVM-Host','--capabilities'],text=True))
        checks['booted_native_privacy_capability_matches_manifest']=native==json.loads(Path('/etc/dmr-image.json').read_text())['build']['capabilities']


    client.evaluate('var w=document.querySelector("#settings-form");w.elements.rf_whitelist_ids.value="1000001,1000002";w.elements.rf_whitelist_enabled.checked=true;w.requestSubmit();true')
    wait_for(lambda:client.evaluate('!document.querySelector("#save-settings").disabled && !document.querySelector("#settings-error").textContent'),120)
    checks['whitelist_saved_in_native_host_config']='WhiteList=1000001,1000002' in Path('/etc/mmdvm-dmr/Host.ini').read_text()
    client.evaluate('var w=document.querySelector("#settings-form");w.elements.rf_whitelist_enabled.checked=false;w.requestSubmit();true')
    wait_for(lambda:client.evaluate('!document.querySelector("#save-settings").disabled && !document.querySelector("#settings-error").textContent'),120)
    stored=json.loads(Path('/etc/mmdvm-dmr/settings.json').read_text())
    checks['whitelist_switch_off_retains_ids']=not stored['rf_whitelist_enabled'] and stored['rf_whitelist_ids']==[1000001,1000002]
    checks['whitelist_switch_off_removes_host_filter']='WhiteList=' not in Path('/etc/mmdvm-dmr/Host.ini').read_text()
    subprocess.run(['systemctl','stop','mmdvm-dmr-host.service','mmdvm-dmr-gateway.service'],timeout=60)
    client.evaluate('document.querySelector("header .brand").click();true')
    wait_for(lambda:client.evaluate('location.pathname === "/dashboard" && document.documentElement.dataset.dmrReady === "1"'),60)
    checks['normal_dashboard_route']=client.evaluate('!document.body.classList.contains("screen") && !!document.querySelector("#system")')
    checks['full_dashboard_uses_readable_font']=client.evaluate('Number(getComputedStyle(document.body).fontWeight)>=600 && getComputedStyle(document.body).fontFamily.includes("Noto Sans CJK SC") && document.documentElement.scrollWidth <= innerWidth')
    client.evaluate('document.querySelector(".view-switch").click();true')
    checks['switch_back_to_screen']=bool(wait_for(lambda:client.evaluate('location.pathname === "/screen" && document.body.classList.contains("screen") && document.documentElement.dataset.dmrReady === "1"'),60))
    client.evaluate('document.querySelector("#settings").click();true')
    wait_for(lambda:client.evaluate('location.pathname === "/settings" && !document.querySelector("#admin-content").hidden'),60)
    stage('testing_oled_pixel_shift_setting')
    before_pixel_setting=Path('/etc/mmdvm-dmr/Host.ini').read_bytes()
    wait_for(lambda:client.evaluate('!document.querySelector("#save-settings").disabled'),60)
    client.evaluate('document.querySelector("[name=oled_pixel_shift]").checked=false;document.querySelector("#settings-form").requestSubmit();true')
    wait_for(lambda:client.evaluate('!document.querySelector("#save-settings").disabled && !document.querySelector("#settings-error").textContent'),120)
    checks['oled_pixel_shift_can_be_disabled']=json.loads(Path('/etc/mmdvm-dmr/settings.json').read_text())['oled_pixel_shift'] is False
    client.evaluate('document.querySelector("[name=oled_pixel_shift]").checked=true;document.querySelector("#settings-form").requestSubmit();true')
    wait_for(lambda:client.evaluate('!document.querySelector("#save-settings").disabled && !document.querySelector("#settings-error").textContent'),120)
    checks['oled_pixel_shift_toggle_keeps_radio_stopped']=json.loads(Path('/etc/mmdvm-dmr/settings.json').read_text())['oled_pixel_shift'] is True and Path('/etc/mmdvm-dmr/Host.ini').read_bytes()==before_pixel_setting and all(subprocess.run(['systemctl','is-active','--quiet',u]).returncode!=0 for u in ['mmdvm-dmr-host.service','mmdvm-dmr-gateway.service'])
    stage('testing_language_switch_in_full_image')
    client.evaluate('document.querySelector("#language-select").value="en";document.querySelector("#language-select").dispatchEvent(new Event("change"));true')
    checks['english_admin_interface']=bool(wait_for(lambda:client.evaluate('document.documentElement.lang === "en" && document.querySelector("#logout")?.textContent === "Sign out" && !document.querySelector("#save-settings").disabled'),60))
    checks['english_whitelist_controls']=client.evaluate('document.querySelector("#rf-whitelist-section").textContent.includes("RF access whitelist")')
    client.evaluate('document.querySelector("header .brand").click();true')
    wait_for(lambda:client.evaluate('location.pathname === "/dashboard" && document.documentElement.dataset.dmrReady === "1"'),60)
    client.evaluate('document.querySelector(".view-switch").click();true')
    checks['english_screen_interface']=bool(wait_for(lambda:client.evaluate('location.pathname === "/screen" && document.documentElement.lang === "en" && document.querySelector("#settings").textContent === "Settings" && document.documentElement.dataset.dmrReady === "1"'),60))
    checks['english_screen_no_page_overflow']=client.evaluate('document.documentElement.scrollWidth <= innerWidth && document.body.scrollHeight <= innerHeight')
    if headless:screenshot(client,'english-caller-800x480')
    client.evaluate('document.querySelector("#settings").click();true')
    wait_for(lambda:client.evaluate('location.pathname === "/settings" && !document.querySelector("#admin-content").hidden'),60)
    client.evaluate('document.querySelector("#language-select").value="zh-CN";document.querySelector("#language-select").dispatchEvent(new Event("change"));true')
    checks['language_switch_back_to_chinese']=bool(wait_for(lambda:client.evaluate('document.documentElement.lang === "zh-CN" && document.querySelector("#logout")?.textContent === "退出登录" && !document.querySelector("#admin-content").hidden && !document.querySelector("#save-settings").disabled'),60))
    client.evaluate('document.querySelector("#logout").click();true')
    checks['logout_blocks_settings']=bool(wait_for(lambda:client.evaluate('(async()=>{const r=await fetch("/api/settings");return r.status===401})()'),60))
    wait_for(lambda:client.evaluate('!document.querySelector("#login-form").hidden && document.querySelector("#login-submit").textContent === "登录"'),60)
    client.evaluate('document.querySelector("#username").value="ui_selftest";document.querySelector("#password").value='+json.dumps(password)+';document.querySelector("#login-form").requestSubmit();true')
    checks['login_before_restart']=bool(wait_for(lambda:client.evaluate('(async()=>{const r=await fetch("/api/session");return (await r.json()).authenticated})()'),120))
    import sys
    sys.path.insert(0,"/opt/dmr-dashboard")
    from dmr_dashboard.control import Controller
    language_result=Controller().execute({'operation':'apply','settings':{'ui_language':'en'}})
    checks['device_default_language_save_keeps_radio_stopped']=not language_result['radio_restarted'] and not language_result['oled_restarted']
    stage('testing_browser_restart')
    client.close();client=None;os.kill(pid,signal.SIGKILL)
    def restarted():
        ps=browser_processes()
        return ps and ps[0][0]!=pid and get_page()
    wait_for(restarted,300)
    page,client=ready_browser(600)
    checks['kiosk_restarts_browser']=bool(page)
    checks['device_default_language_survives_guest_restart']=client.evaluate('document.documentElement.lang === "en"')
    checks['guest_session_not_retained_after_crash']=bool(wait_for(lambda:client.evaluate('(async()=>{const r=await fetch("/api/session");return !(await r.json()).authenticated})()'),120))
    if Path('/etc/dmr-caller-browser-selftest-image').is_file():
        stage('testing_active_caller_browser_rendering')
        import importlib.util
        fixture_spec=importlib.util.spec_from_file_location('caller_browser_selftest','/usr/local/lib/dmr-caller-browser-selftest.py')
        fixture_module=importlib.util.module_from_spec(fixture_spec);fixture_spec.loader.exec_module(fixture_module)
        fixture_module.run(client,checks,details,screenshot,wait_for)
    stage('testing_private_update_snapshot')
    import hashlib,sqlite3,tarfile,tempfile
    from dmr_dashboard.config_snapshot import create_snapshot
    from dmr_dashboard.control import request
    checks['maintenance_controller_lock_capability']=request('maintenance_capabilities').get('configuration_lock_schema')==1
    def configuration_fingerprints():
        return {str(p):hashlib.sha256(p.read_bytes()).digest() for p in Path('/etc/mmdvm-dmr').iterdir() if p.is_file()}
    def radio_invocations():
        return {u:subprocess.check_output(['systemctl','show',u,'--property=InvocationID','--value'],text=True).strip() for u in ('mmdvm-dmr-host','mmdvm-dmr-gateway','dmr-dashboard','dmr-control')}
    config_before=configuration_fingerprints();radio_before=radio_invocations()
    snapshot=create_snapshot()
    archive=Path('/var/backups/dmr-updates')/snapshot['snapshot_id']/'snapshot.tar.gz'
    checks['private_update_snapshot_completed']=snapshot.get('ok') is True and snapshot.get('sqlite_databases',0)>=1
    checks['private_update_snapshot_permissions']=archive.stat().st_mode&0o777==0o600 and archive.parent.stat().st_mode&0o777==0o700
    with tarfile.open(archive) as source, tempfile.TemporaryDirectory() as directory:
        restored=Path(directory)/'auth.sqlite'
        restored.write_bytes(source.extractfile('payload/var/lib/dmr-dashboard/auth.sqlite').read())
        database=sqlite3.connect(restored)
        try:checks['private_snapshot_retains_web_administrator']=database.execute('SELECT COUNT(*) FROM users WHERE name=?',('ui_selftest',)).fetchone()[0]==1
        finally:database.close()
    checks['private_snapshot_keeps_business_configuration']=configuration_fingerprints()==config_before
    checks['private_snapshot_does_not_restart_services']=radio_invocations()==radio_before
    if Path('/etc/dmr-release-package-selftest-image').is_file():
        stage('testing_formal_release_application_update')
        release_probe=subprocess.run(['/usr/bin/python3','-B','/usr/local/lib/dmr-application-release-selftest.py'],input=json.dumps({'username':'ui_selftest','password':password}),capture_output=True,text=True,timeout=600)
        release_lines=[line[len('DMR_RELEASE_PACKAGE_SELFTEST='):] for line in release_probe.stdout.splitlines() if line.startswith('DMR_RELEASE_PACKAGE_SELFTEST=')]
        if not release_lines:raise RuntimeError('Formal release installation did not report')
        for line in release_probe.stdout.splitlines():
            if line.startswith('DMR_RELEASE_TEST_LOG='):print(line,flush=True)
        release_result=json.loads(release_lines[-1])
        checks.update({'formal_release_'+name:value for name,value in release_result['checks'].items()})
        checks['formal_release_process_succeeded']=release_probe.returncode==0 and release_result['passed']
        details['formal_release_installation']=release_result['details']
    else:
        stage('testing_real_application_updates')
        update_probe=subprocess.run(['/usr/bin/python3','-B','/usr/local/lib/dmr-application-update-selftest.py'],input=json.dumps({'username':'ui_selftest','password':password}),capture_output=True,text=True,timeout=5400)
        update_lines=[line[len('DMR_UPDATE_SELFTEST='):] for line in update_probe.stdout.splitlines() if line.startswith('DMR_UPDATE_SELFTEST=')]
        if not update_lines:raise RuntimeError('Application update integration did not report')
        update_result=json.loads(update_lines[-1])
        checks.update({'application_update_'+name:value for name,value in update_result['checks'].items()})
        checks['application_update_process_succeeded']=update_probe.returncode==0 and update_result['passed']
        details['application_update_integration']=update_result['details']
    details['browser_inspection']='Test-only loopback DevTools port, disable-gpu for the GPU-less QEMU model; actual updated production kiosk launcher and its private runtime profile; no sandbox-disable flags.'
except Exception as exc:
    details['error']=type(exc).__name__+': '+str(exc)
    if client:
        try:
            details['failure_document']=client.evaluate('({url:location.href,title:document.title,body:document.body?.innerText.slice(0,2000)})')
            screenshot(client,'failure-document')
        except Exception as diagnostic_error:details['diagnostic_error']=str(diagnostic_error)
    checks['completed_without_exception']=False
finally:
    if fake_uart:
        Path('/dev/ttyAMA99').unlink(missing_ok=True)
        for descriptor in fake_uart:os.close(descriptor)
    if desktop and desktop.poll() is None:
        try:os.killpg(desktop.pid,signal.SIGTERM)
        except ProcessLookupError:pass
    result={'environment':'ARM64 QEMU raspi4b, headless Wayland/pixman with test-only Chromium disable-gpu, actual labwc-pi XDG autostart and Chromium; not Pi 5 display validation','fixture':('Production headless preset account and SSH policy used without account substitution. Isolated loopback SSH and Nginx, no external network or RF devices.' if Path('/etc/dmr-headless-image').exists() else 'Official wizard substituted in disposable test copy; no external network or RF devices.'),'checks':checks,'details':details,'passed':bool(checks) and all(checks.values()),'test_driver_navigated':False,'shutdown_verified':False}
    print('DMR_GUI_SELFTEST='+json.dumps(result),flush=True)
    Path('/run/dmr-gui-selftest.json').write_text(json.dumps(result))
    if result['passed'] and Path('/var/lib/dmr-update-reboot-selftest/expected.json').is_file():
        from dmr_dashboard.app_transaction import _atomic_json
        _atomic_json(Path('/var/lib/dmr-update-reboot-selftest/first-boot.json'),result)
        os.sync()
        print('DMR_UPDATE_REBOOT_READY=1',flush=True)
        while True:time.sleep(1)  # Host forcibly terminates this disposable VM.

    if not result['passed'] and Path('/run/dmr-ui-desktop.log').exists():
        for line in Path('/run/dmr-ui-desktop.log').read_text(errors='replace').splitlines()[-60:]:print('DMR_GUI_LOG='+line,flush=True)
raise SystemExit(0 if result['passed'] else 1)