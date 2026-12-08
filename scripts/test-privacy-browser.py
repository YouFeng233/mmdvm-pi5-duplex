#!/usr/bin/env python3
"""Real headless browser against the throwaway Linux privacy UI fixture."""
import argparse,base64,hashlib,importlib.util,json,os,platform,socket,subprocess,tempfile,time
from pathlib import Path
from urllib.request import urlopen
P=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('devtools',P/'scripts/test-fixtures/devtools.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
p=argparse.ArgumentParser();p.add_argument('--browser',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--url',default='http://127.0.0.1:18765/settings');a=p.parse_args()
a.output.parent.mkdir(parents=True,exist_ok=True);a.output.unlink(missing_ok=True)
checks={};KEY=bytes(range(32)).hex()
def wait(fn,timeout=40):
 end=time.monotonic()+timeout
 while time.monotonic()<end:
  try:
   value=fn()
   if value:return value
  except (OSError,ValueError,RuntimeError):pass
  time.sleep(.15)
 raise AssertionError('Browser condition timed out')
with tempfile.TemporaryDirectory(prefix='dmr-privacy-ui-') as directory:
 profile=Path(directory).resolve();assert profile.parent==Path(tempfile.gettempdir()).resolve() and profile.name.startswith('dmr-privacy-ui-')
 command=[str(a.browser),'--headless=new','--remote-debugging-port=0','--user-data-dir='+str(profile),'--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-component-update','--disable-sync','--disable-gpu','--window-size=1280,1000','--force-device-scale-factor=1','about:blank']
 log=(a.output.parent/'privacy-browser.log').open('wb')
 process=subprocess.Popen(command,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
 client=None
 try:
  portfile=profile/'DevToolsActivePort';wait(lambda:portfile.is_file());port=int(portfile.read_text().splitlines()[0])
  def pages():
   with urlopen(f'http://127.0.0.1:{port}/json/list',timeout=3) as response:return json.load(response)
  page=wait(lambda:next((x for x in pages() if x.get('type')=='page'),None));client=module.Devtools(page['webSocketDebuggerUrl'])
  ev=client.evaluate;client.call('Page.enable');version=client.call('Browser.getVersion')['product']
  client.call('Page.navigate',{'url':a.url});wait(lambda:ev('document.readyState==="complete" && !!document.querySelector("#login-form")'))
  ev('document.querySelector("#username").value="admin";document.querySelector("#password").value="Local-test-password-only";document.querySelector("#login-form").requestSubmit()')
  wait(lambda:ev('!document.querySelector("#admin-content").hidden && !document.querySelector("#privacy-fields").disabled && !document.querySelector("#save-settings").disabled'))
  checks['authenticated_form_loaded']=True
  backend=ev('(async()=>await(await fetch("/__fixture/provenance")).json())()')
  for path,digest in backend.items():assert hashlib.sha256((P/path).read_bytes()).hexdigest()==digest,path
  checks['backend_loaded_current_sources']=True
  def state():return ev('(async()=>await (await fetch("/api/privacy")).json())()')
  initial=state();assert initial['capable'] and not initial['enabled'] and not initial['key_present'];checks['default_off_and_no_key']=True
  ev('document.querySelector("#privacy-enabled").checked=true;document.querySelector("#privacy-key").value='+json.dumps(KEY)+';document.querySelector("#privacy-form").requestSubmit()')
  wait(lambda:ev('!document.querySelector("#save-privacy").disabled && document.querySelector("#privacy-key").value===""') and state()['enabled'])
  assert state()['key_valid'];checks['enable_saved_and_input_cleared']=True
  public=ev('(async()=>Promise.all(["/api/state","/api/settings","/api/privacy"].map(async p=>await(await fetch(p)).text())))()');assert all(KEY not in text for text in public);checks['api_responses_never_return_test_key']=True
  ev('document.querySelector("#privacy-form").requestSubmit()');wait(lambda:ev('document.querySelector("#privacy-status").textContent.includes("没有变化")'))
  assert state()['key_id']==1 and state()['key_valid'];checks['blank_keeps_key_and_noop_status_correct']=True
  ev('document.querySelector("#privacy-key-id").value="7";document.querySelector("#privacy-form").requestSubmit()');wait(lambda:state()['key_id']==7 and ev('!document.querySelector("#save-privacy").disabled'))
  checks['key_id_change_with_blank_key']=True
  ev('document.querySelector("#settings-form").elements.color_code.value="3";document.querySelector("#settings-form").requestSubmit()')
  wait(lambda:ev('!document.querySelector("#save-settings").disabled && document.querySelector("#settings-status").textContent.includes("保存")'))
  assert state()['enabled'] and state()['key_valid'];checks['normal_radio_form_keeps_encryption']=True
  client.call('Page.navigate',{'url':a.url+'?lang=en'})
  wait(lambda:ev('document.documentElement.lang==="en" && !document.querySelector("#privacy-fields").disabled && document.querySelector("#privacy-section h2").textContent.includes("Optional RF")'))
  assert ev('document.querySelector("#privacy-status").textContent.includes("RF encryption is on")');checks['english_static_and_dynamic_text']=True
  ev('document.querySelector("#privacy-section").scrollIntoView({block:"start"})')
  assert ev('document.documentElement.scrollWidth<=innerWidth');checks['desktop_layout_no_horizontal_overflow']=True
  assert ev('document.querySelector("#privacy-section h2").getBoundingClientRect().top>=document.querySelector("#settings-status").getBoundingClientRect().bottom');checks['section_heading_clears_sticky_status']=True
  screenshot=client.call('Page.captureScreenshot',{'format':'png'})['data'];(a.output.parent/'privacy-admin-en.png').write_bytes(base64.b64decode(screenshot))
  client.call('Emulation.setDeviceMetricsOverride',{'width':800,'height':1000,'deviceScaleFactor':1,'mobile':False})
  assert ev('document.documentElement.scrollWidth<=innerWidth');checks['800px_admin_layout_no_horizontal_overflow']=True
  (a.output.parent/'privacy-admin-800.png').write_bytes(base64.b64decode(client.call('Page.captureScreenshot',{'format':'png'})['data']))
  ev('document.querySelector("#privacy-enabled").checked=false;document.querySelector("#privacy-form").requestSubmit()');wait(lambda:not state()['enabled'] and ev('!document.querySelector("#save-privacy").disabled'))
  assert state()['key_present'] and state()['key_valid'];checks['disable_preserves_saved_key']=True
  ev('document.querySelector("#privacy-delete").checked=true;document.querySelector("#privacy-delete").dispatchEvent(new Event("change"));document.querySelector("#privacy-form").requestSubmit()');wait(lambda:not state()['key_present'] and ev('!document.querySelector("#save-privacy").disabled'))
  checks['explicit_delete_removes_key']=True
  ev('document.querySelector("#privacy-key").value='+json.dumps(KEY)+';document.querySelector("#logout").click()');wait(lambda:ev('document.querySelector("#admin-content").hidden && document.querySelector("#privacy-key").value===""'))
  checks['logout_clears_unsaved_key']=True
  report=dict(passed=True,platform=platform.system(),browser=version,checks=checks,fixture='ARM64 Docker backend, simulated service/capability runner, synthetic identity/key, local loopback proxy; no modem or BrandMeister',source_sha256={path.relative_to(P).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in [Path(__file__),P/'scripts/test-fixtures/devtools.py',P/'scripts/test-fixtures/privacy-ui-server.py',P/'dashboard/dmr_dashboard/privacy.py',P/'dashboard/dmr_dashboard/control.py',P/'dashboard/dmr_dashboard/server.py',P/'dashboard/dmr_dashboard/static/settings.js',P/'dashboard/dmr_dashboard/static/settings.html',P/'dashboard/dmr_dashboard/static/settings.css',P/'dashboard/dmr_dashboard/static/i18n.js',P/'dashboard/tests/test_privacy.py']})
  a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
 finally:
  if client:client.close()
  process.terminate()
  try:process.wait(timeout=10)
  except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
  log.close()
