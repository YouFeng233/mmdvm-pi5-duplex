"""Muted headless browser acceptance against the synthetic local fixture only."""
import argparse,sys,subprocess,urllib.request,json,time,uuid,base64,shutil,tempfile,os
from urllib.parse import urlsplit
from pathlib import Path
parser=argparse.ArgumentParser()
parser.add_argument('--edge',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--url',default='http://127.0.0.1:18791')
parser.add_argument('--debug-port',type=int,default=19391)
args=parser.parse_args()
parsed=urlsplit(args.url)
if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.path or parsed.query or parsed.fragment:
 parser.error('Use the local synthetic fixture origin only')
sys.path.insert(0,str(Path(__file__).parent/'test-fixtures'))
from devtools import Devtools
root=args.output.resolve();root.mkdir(parents=True,exist_ok=True)
profile_parent=Path(tempfile.gettempdir()).resolve()
profile=profile_parent/('dmr-recording-edge-'+uuid.uuid4().hex)
edge=args.edge
process=subprocess.Popen([str(edge),'--headless=new','--disable-gpu','--mute-audio','--disable-extensions','--disable-background-networking','--disable-component-update','--disable-sync','--no-first-run','--no-default-browser-check','--remote-debugging-port='+str(args.debug_port),'--remote-allow-origins=*','--user-data-dir='+str(profile),'--window-size=1280,900','about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
client=None;checks={}
def wait(expression,timeout=15):
 deadline=time.monotonic()+timeout
 while time.monotonic()<deadline:
  value=client.evaluate(expression)
  if value:return value
  time.sleep(.1)
 raise AssertionError('Browser wait failed: '+expression)
def navigate(url):
 marker=uuid.uuid4().hex
 client.evaluate("document.documentElement.dataset.fixtureNavigation="+json.dumps(marker))
 client.call('Page.navigate',{'url':url})
 wait("location.href==="+json.dumps(url)+"&&document.readyState==='complete'&&document.documentElement.dataset.fixtureNavigation!=="+json.dumps(marker))
try:
 deadline=time.monotonic()+15
 while True:
  try:
   pages=json.load(urllib.request.urlopen('http://127.0.0.1:'+str(args.debug_port)+'/json',timeout=1))
   page=next(x for x in pages if x.get('type')=='page');break
  except Exception:
   if time.monotonic()>=deadline:raise
   time.sleep(.1)
 client=Devtools(page['webSocketDebuggerUrl']);client.call('Page.enable')
 client.call('Emulation.setDeviceMetricsOverride',{'width':1280,'height':900,'deviceScaleFactor':1,'mobile':False})
 navigate(args.url+'/recordings')
 wait("document.getElementById('recording-status').textContent.includes('登录')")
 checks['anonymous_no_records']=client.evaluate("document.getElementById('recording-rows').children.length===0")
 result=client.evaluate("""fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'synthetic-admin',password:'SyntheticTestOnly-829'})}).then(async r=>({status:r.status,body:await r.json()}))""")
 assert result['status']==200,result
 navigate(args.url+'/recordings')
 wait("document.getElementById('recording-rows').children.length===50")
 checks['authenticated_page_50']=True
 checks['no_horizontal_page_overflow']=client.evaluate("document.documentElement.scrollWidth<=innerWidth")
 client.evaluate("document.getElementById('recording-more').click()")
 wait("document.getElementById('recording-rows').children.length===52")
 checks['pagination_52_no_duplicate']=client.evaluate("new Set([...document.querySelectorAll('#recording-rows tr')].map(x=>x.innerText)).size===52")
 client.evaluate("document.getElementById('recording-slot').value='2';document.getElementById('recording-target').value='11';document.getElementById('recording-filters').requestSubmit()")
 wait("document.getElementById('recording-rows').children.length===26")
 checks['slot_target_filter']=client.evaluate("[...document.querySelectorAll('#recording-rows tr')].every(x=>x.children[1].textContent.includes('TS2')&&x.children[3].textContent==='TG 11')")
 client.call('Runtime.evaluate',{'expression':"document.querySelector('#recording-rows button').click()", 'userGesture':True})
 audio=wait("(()=>{const a=document.getElementById('recording-audio');return a.currentTime>.3&&({duration:a.duration,time:a.currentTime,paused:a.paused,error:a.error?.code||null,ready:a.readyState});})()")
 checks['real_wav_playback']=audio['duration']==2.4 and not audio['paused'] and not audio['error']
 client.evaluate("document.getElementById('recording-audio').currentTime=1.5")
 wait("document.getElementById('recording-audio').currentTime>=1.5")
 checks['seek_supported']=True
 client.evaluate("document.getElementById('recording-audio').pause();document.documentElement.scrollTop=0")
 screenshot=client.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
 (root/'recordings-desktop-synthetic.png').write_bytes(base64.b64decode(screenshot['data']))
 client.call('Emulation.setDeviceMetricsOverride',{'width':800,'height':480,'deviceScaleFactor':1,'mobile':False})
 checks['small_screen_no_page_overflow']=client.evaluate("document.documentElement.scrollWidth<=innerWidth")
 screenshot=client.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
 (root/'recordings-800x480-synthetic.png').write_bytes(base64.b64decode(screenshot['data']))
 client.evaluate("localStorage.setItem('dmr.language','en')")
 navigate(args.url+'/recordings')
 wait("document.querySelector('h1').textContent==='Call recordings'")
 wait("document.getElementById('recording-rows').children.length===50")
 checks['english_labels_and_rows']=client.evaluate("document.getElementById('recording-status').textContent==='Recording disabled'&&document.querySelector('#recording-rows button').textContent==='Play'")
 navigate(args.url+'/settings/power?lang=en')
 wait("document.getElementById('power-state').textContent==='Configuration service has not started'")
 checks['power_dynamic_error_english']=client.evaluate("document.getElementById('power-prepare').disabled")
 report={'scope':'Synthetic isolated fixture, not real RF or production recorder acceptance','checks':checks,'audio':audio}
 (root/'browser-result.json').write_text(json.dumps(report,indent=2))
 assert all(checks.values()),checks
 print(json.dumps(report))
finally:
 if client:
  try:client.call('Browser.close')
  except Exception:pass
  client.close()
 try:process.wait(timeout=10)
 except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=10)
 assert profile.resolve().is_relative_to(profile_parent) and profile.name.startswith('dmr-recording-edge-') and not profile.is_symlink()
 if profile.exists():shutil.rmtree('\\\\?\\'+str(profile.resolve()) if os.name=='nt' else profile)
