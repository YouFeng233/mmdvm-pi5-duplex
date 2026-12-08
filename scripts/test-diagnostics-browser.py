#!/usr/bin/env python3
"""Actual local browser against a synthetic diagnostic/Caller backend; no RF."""
import argparse,base64,hashlib,importlib.util,json,os,subprocess,sys,tempfile,threading,time
from datetime import datetime,timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen
PROJECT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(PROJECT/'dashboard'))
from dmr_dashboard.state import State
from dmr_dashboard.server import handler
spec=importlib.util.spec_from_file_location('devtools',PROJECT/'scripts/test-fixtures/devtools.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
p=argparse.ArgumentParser();p.add_argument('--browser',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(exist_ok=True,parents=True)
checks={};client=None;process=None

def wait(fn):
 end=time.monotonic()+45
 while time.monotonic()<end:
  try:
   if fn():return
  except (OSError,RuntimeError,ValueError):pass
  time.sleep(.15)
 raise AssertionError('Browser condition timed out')

with tempfile.TemporaryDirectory(prefix='dmr-diagnostic-browser-') as directory:
 root=Path(directory);state=State(root/'calls.sqlite');state.broker_connection(True);state.services={'host':'active','gateway':'active'};state.modem={'open':None,'problem':'connection_evidence_unavailable'}
 for slot in (1,2):state.ingest('dmr-host/json',json.dumps({'DMR':{'action':'start','timestamp':datetime.now(timezone.utc).isoformat(),'slot':slot,'src_id':1000000+slot,'src_info':'TEST'+str(slot),'dst_id':91,'source':'network','group':'yes'}}))
 server=ThreadingHTTPServer(('127.0.0.1',0),handler(state));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base='http://127.0.0.1:'+str(server.server_address[1])
 profile=root/'profile';log=(a.output/'browser.log').open('wb')
 try:
  process=subprocess.Popen([str(a.browser),'--headless=new','--remote-debugging-port=0','--user-data-dir='+str(profile),'--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-component-update','--disable-sync','--disable-gpu','--window-size=1280,800','--force-device-scale-factor=1','about:blank'],stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
  wait(lambda:(profile/'DevToolsActivePort').is_file());port=int((profile/'DevToolsActivePort').read_text().splitlines()[0])
  with urlopen('http://127.0.0.1:'+str(port)+'/json/list') as r:page=next(x for x in json.load(r) if x.get('type')=='page')
  client=module.Devtools(page['webSocketDebuggerUrl']);ev=client.evaluate
  client.call('Page.navigate',{'url':base+'/dashboard?lang=zh-CN'})
  wait(lambda:ev('document.documentElement.dataset.dmrReady==="1" && document.querySelector("#modem").textContent.includes("通信状态未知")'))
  checks['chinese_unknown_is_not_initialization_failure']=ev('!document.querySelector("#modem").textContent.includes("初始化失败")')
  time.sleep(2)
  checks['unknown_diagnostics_keep_both_caller_cards_active']=ev('[1,2].every(n=>document.querySelector("#slot"+n).classList.contains("active"))') and not state.snapshot()['history']
  (a.output/'unknown-diagnostics-zh.png').write_bytes(base64.b64decode(client.call('Page.captureScreenshot',{'format':'png'})['data']))
  client.call('Page.navigate',{'url':base+'/dashboard?lang=en'})
  wait(lambda:ev('document.documentElement.lang==="en" && document.querySelector("#modem").textContent.includes("Connection status unknown")'))
  checks['english_unknown_label']=True
  with state.lock:state.modem={'open':None,'problem':'diagnostics_unavailable'}
  wait(lambda:ev('document.querySelector("#modem").textContent.includes("Connection status unknown")'))
  checks['query_error_keeps_both_caller_cards_active']=all(state.snapshot()['slots'][str(n)]['status']=='active' for n in (1,2))
  (a.output/'unknown-diagnostics-en.png').write_bytes(base64.b64decode(client.call('Page.captureScreenshot',{'format':'png'})['data']))
  with state.lock:state.modem={'open':False,'problem':'no_reply'}
  wait(lambda:ev('[1,2].every(n=>!document.querySelector("#slot"+n).classList.contains("active")) && document.querySelector("#modem").textContent.includes("Initialization failed")'))
  checks['explicit_failure_still_interrupts_both_slots']=all(state.snapshot()['slots'][str(n)]['status']=='interrupted' for n in (1,2))
  checks['explicit_failure_retains_two_history_entries']=len(state.snapshot()['history'])==2
  (a.output/'explicit-failure-en.png').write_bytes(base64.b64decode(client.call('Page.captureScreenshot',{'format':'png'})['data']))
  report={'passed':all(checks.values()),'checks':checks,'browser':client.call('Browser.getVersion')['product'],'scope':'Windows native browser; real local HTTP state and production DOM/JS, synthetic diagnostic and Caller input; no physical radio, MQTT or real BrandMeister assertion','source_sha256':{str(p.relative_to(PROJECT)).replace(chr(92),'/'):hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__),PROJECT/'dashboard/dmr_dashboard/diagnostics.py',PROJECT/'dashboard/dmr_dashboard/state.py',PROJECT/'dashboard/dmr_dashboard/static/app.js',PROJECT/'dashboard/dmr_dashboard/static/settings.js',PROJECT/'dashboard/dmr_dashboard/static/i18n.js']}}
  (a.output/'verification.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report));assert report['passed']
 finally:
  if client:client.close()
  if process:
   process.terminate()
   try:process.wait(timeout=10)
   except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
  log.close();server.shutdown();server.server_close();thread.join(timeout=3);state.close()
