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
 navigate(args.url+'/settings/recording?lang=en')
 wait("document.querySelector('h1').textContent==='Recording settings'&&!document.getElementById('recording-config-fields').disabled")
 checks['recording_default_off_no_channels']=client.evaluate("!document.getElementById('recording-enabled').checked&&document.getElementById('recording-channel-rows').children.length===0")
 checks['nfs_default_off_empty_source']=client.evaluate("!document.getElementById('recording-nfs-enabled').checked&&document.getElementById('recording-nfs-source').value===''&&document.getElementById('recording-nfs-directory').value==='/mnt/nas/dmr-recordings'")
 client.evaluate("document.getElementById('recording-enabled').checked=true;document.getElementById('recording-config-form').requestSubmit()")
 wait("document.getElementById('recording-config-error').textContent.includes('authorized channels')")
 checks['cannot_enable_without_explicit_channels']=client.evaluate("fetch('/api/recording/settings').then(r=>r.json()).then(v=>!v.configuration.enabled&&v.configuration.channels.length===0)")
 client.evaluate("""document.getElementById('recording-enabled').checked=false;
 document.getElementById('recording-add-channel').click();
 document.querySelector('[data-field=target]').value='9';
 document.querySelector('[data-field=slot]').value='2';
 document.querySelector('[data-field=direction]').value='NET';
 document.querySelector('[data-field=private]').value='1';
 document.getElementById('recording-limit').value='50';
 document.getElementById('recording-days').value='0';
 document.getElementById('recording-directory').value='/srv/ui-authorized-recordings';
 document.getElementById('recording-config-form').requestSubmit();""")
 wait("fetch('/api/recording/settings').then(r=>r.json()).then(v=>v.configuration.limit_bytes===50000000000&&v.configuration.directory==='/srv/ui-authorized-recordings')")
 checks['fifty_gb_retention_off_and_direction_saved']=client.evaluate("fetch('/api/recording/settings').then(r=>r.json()).then(v=>v.configuration.retention_days===0&&v.configuration.channels[0].slot===2&&v.configuration.channels[0].direction==='NET'&&v.configuration.channels[0].private===true&&!v.configuration.enabled)")
 wait("!document.getElementById('recording-config-fields').disabled")
 client.evaluate("document.getElementById('recording-nfs-enabled').checked=true;document.getElementById('recording-config-form').requestSubmit()")
 wait("document.getElementById('recording-config-error').textContent.includes('expected mount source')")
 checks['nfs_source_required_before_post']=client.evaluate("fetch('/api/recording/settings').then(r=>r.json()).then(v=>!v.configuration.nfs_enabled)")
 client.evaluate("""document.getElementById('recording-nfs-source').value='synthetic-nas:/archive';
 document.getElementById('recording-nfs-directory').value='/mnt/synthetic-ui-archive';
 document.getElementById('recording-config-form').requestSubmit();""")
 wait("fetch('/api/recording/settings').then(r=>r.json()).then(v=>v.configuration.nfs_enabled&&v.configuration.nfs_source==='synthetic-nas:/archive')")
 wait("!document.getElementById('recording-config-fields').disabled&&document.getElementById('recording-archive-status').textContent.includes('queue idle')")
 checks['nfs_explicit_destination_saved']=client.evaluate("document.getElementById('recording-nfs-directory').value==='/mnt/synthetic-ui-archive'")
 client.evaluate("document.getElementById('recording-nfs-enabled').checked=false;document.getElementById('recording-config-form').requestSubmit()")
 wait("fetch('/api/recording/settings').then(r=>r.json()).then(v=>!v.configuration.nfs_enabled&&v.configuration.nfs_source==='synthetic-nas:/archive')")
 wait("!document.getElementById('recording-config-fields').disabled")
 checks['nfs_disable_retains_destination']=client.evaluate("document.getElementById('recording-nfs-source').value==='synthetic-nas:/archive'")
 client.evaluate("""window.fixturePostCount=0;window.fixtureSavedFetch=window.fetch;
 window.fetch=async (...args)=>{
  if(args[0]==='/api/recording/settings'&&args[1]?.method==='POST'){
   window.fixturePostCount++;await window.fixtureSavedFetch(...args);
   throw new TypeError('synthetic connection loss after committed settings');
  }
  return window.fixtureSavedFetch(...args);
 };
 document.getElementById('recording-days').value='7';
 document.getElementById('recording-days').dispatchEvent(new Event('input',{bubbles:true}));
 document.getElementById('recording-config-form').requestSubmit();""")
 wait("fetch('/api/recording/settings').then(r=>r.json()).then(v=>v.configuration.retention_days===7)")
 wait("!document.getElementById('recording-config-fields').disabled&&document.getElementById('recording-config-error').textContent===''")
 checks['lost_save_response_follows_state_without_duplicate_post']=client.evaluate("window.fixturePostCount===1")
 client.evaluate("window.fetch=window.fixtureSavedFetch;delete window.fixtureSavedFetch")
 client.evaluate("document.querySelector('[data-field=target]').value='12345';document.querySelector('[data-field=target]').dispatchEvent(new Event('input',{bubbles:true}));document.getElementById('recording-nfs-source').value='unsaved-nas:/archive';document.dispatchEvent(new Event('visibilitychange'))")
 wait("document.getElementById('recording-config-status').textContent.includes('unsaved')")
 checks['polling_preserves_unsaved_edits']=client.evaluate("document.querySelector('[data-field=target]').value==='12345'&&document.getElementById('recording-nfs-source').value==='unsaved-nas:/archive'")
 client.evaluate("""window.fixtureOriginalFetch=window.fetch;
 window.fetch=async (...args)=>{
  if(args[0]==='/api/recording/settings'&&(!args[1]||args[1].method==='GET')){
   const value=await (await window.fixtureOriginalFetch(...args)).json();
   value.active_writers=1;value.can_apply=false;
   return new Response(JSON.stringify(value),{status:200,headers:{'Content-Type':'application/json'}});
  }
  return window.fixtureOriginalFetch(...args);
 };document.dispatchEvent(new Event('visibilitychange'));""")
 wait("document.getElementById('recording-config-save').disabled")
 checks['busy_recording_disables_configuration_save']=True
 client.evaluate("window.fetch=window.fixtureOriginalFetch;delete window.fixtureOriginalFetch")
 client.evaluate("""window.fixtureArchiveFetch=window.fetch;
 window.fetch=async (...args)=>{
  if(args[0]==='/api/recording/settings'&&(!args[1]||args[1].method==='GET')){
   const v=await (await window.fixtureArchiveFetch(...args)).json();
   v.can_apply=false;v.busy_io=true;v.active_writers=0;v.queued_frames=0;v.pending_archive=3;
   v.archive_worker={busy:true,foreign_worker:false,warning:''};
   return new Response(JSON.stringify(v),{status:200,headers:{'Content-Type':'application/json'}});
  }return window.fixtureArchiveFetch(...args);
 };document.dispatchEvent(new Event('visibilitychange'));""")
 wait("document.getElementById('recording-config-save').disabled&&document.getElementById('recording-archive-status').textContent.includes('Archiving')")
 checks['busy_archive_disables_save_and_preserves_edits']=client.evaluate("document.getElementById('recording-nfs-source').value==='unsaved-nas:/archive'")
 client.evaluate("window.fetch=window.fixtureArchiveFetch;delete window.fixtureArchiveFetch")
 navigate(args.url+'/recordings?lang=en')
 wait("document.getElementById('recording-rows').children.length===50")
 client.evaluate("""window.fixtureArchiveBase=window.fetch;
 window.fixtureArchiveValue={nfs_enabled:false,pending_archive:3,archive_worker:{busy:false,foreign_worker:false,warning:''}};
 window.fetch=async (...args)=>{
  if(args[0]==='/api/recordings/status'){
   const v=await (await window.fixtureArchiveBase(...args)).json();
   return new Response(JSON.stringify({...v,...window.fixtureArchiveValue}),{status:200,headers:{'Content-Type':'application/json'}});
  }return window.fixtureArchiveBase(...args);
 };document.dispatchEvent(new Event('visibilitychange'));""")
 wait("document.getElementById('recording-archive-status').textContent==='Archiving paused; pending recordings retained · Pending: 3'")
 checks['paused_archive_pending_visible_in_english']=True
 client.evaluate("window.fixtureArchiveValue={nfs_enabled:true,pending_archive:3,archive_worker:{busy:true,foreign_worker:true,warning:''}};document.dispatchEvent(new Event('visibilitychange'))")
 wait("document.getElementById('recording-archive-status').textContent.includes('previous archive process')")
 checks['foreign_archive_wait_displayed']=True
 client.evaluate("window.fixtureArchiveValue={nfs_enabled:true,pending_archive:3,archive_worker:{busy:false,foreign_worker:false,warning:'归档未完成，保留本地录音并稍后重试'}};document.dispatchEvent(new Event('visibilitychange'))")
 wait("document.getElementById('recording-archive-status').textContent.includes('retained for retry')")
 checks['archive_failure_keeps_playback_controls']=client.evaluate("document.querySelector('#recording-rows button').disabled===false")
 client.evaluate("window.fixtureArchiveValue={nfs_enabled:true,pending_archive:3,archive_worker:null};document.dispatchEvent(new Event('visibilitychange'))")
 wait("document.getElementById('recording-archive-status').textContent.includes('status is unknown')")
 checks['unknown_worker_never_shows_idle']=True
 client.evaluate("window.fetch=window.fixtureArchiveBase;delete window.fixtureArchiveBase")

 navigate(args.url+'/settings/recording?lang=zh-CN')
 wait("document.querySelector('h1').textContent==='录音设置'&&!document.getElementById('recording-config-fields').disabled")
 client.call('Emulation.setDeviceMetricsOverride',{'width':800,'height':480,'deviceScaleFactor':1,'mobile':False})
 nfs_layout=client.evaluate("({width:document.documentElement.scrollWidth,viewport:innerWidth,font:Number(getComputedStyle(document.getElementById('recording-nfs-source')).fontWeight)})")
 checks['nfs_settings_800px_no_overflow_and_bold']=nfs_layout['width']<=nfs_layout['viewport'] and nfs_layout['font']>=600
 client.evaluate("document.getElementById('recording-nfs-source').scrollIntoView({block:'center'})")
 small=client.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
 (root/'recording-settings-nfs-800x480-synthetic.png').write_bytes(base64.b64decode(small['data']))
 client.evaluate("document.documentElement.scrollTop=0")
 client.call('Emulation.setDeviceMetricsOverride',{'width':1280,'height':900,'deviceScaleFactor':1,'mobile':False})
 metrics=client.call('Page.getLayoutMetrics')
 height=metrics.get('cssContentSize',metrics['contentSize'])['height']
 screenshot=client.call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':True,
     'clip':{'x':0,'y':0,'width':1280,'height':min(height,2500),'scale':1}})
 (root/'recording-settings-synthetic.png').write_bytes(base64.b64decode(screenshot['data']))
 report={'scope':'Synthetic isolated fixture, not real RF or production recorder acceptance','checks':checks,'audio':audio,'nfs_layout':nfs_layout}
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
