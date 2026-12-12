(()=>{
'use strict';
const $=id=>document.getElementById(id),t=text=>window.DMRi18n?.t(text)||text;
let cursor=null,version=0,loading=false,statusTimer=null;
function text(id,value){$(id).textContent=value;}
function amount(value){return !Number.isFinite(value)?'—':value<1024**3?(value/1024**2).toFixed(1)+' MiB':(value/1024**3).toFixed(2)+' GiB';}
async function api(url){
 const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),7000);
 try{
  const response=await fetch(url,{cache:'no-store',signal:abort.signal});
  if(response.status===401||response.ok){
   DMRSession.sync(response.ok);
   $('admin-login').hidden=response.ok;
  }
  const value=await response.json();
  if(!response.ok)throw new Error(t(value.error||'录音服务暂不可用'));
  return value;
 }finally{clearTimeout(timer);}
}
function filters(){
 const query=new URLSearchParams({limit:'50'});
 for(const [id,name] of [['recording-from','from'],['recording-to','to']]){
  if($(id).value){const value=new Date($(id).value).getTime()/1000;if(!Number.isFinite(value))throw new Error(t('时间无效'));query.set(name,String(value));}
 }
 if($('recording-slot').value)query.set('slot',$('recording-slot').value);
 if($('recording-target').value)query.set('tg',$('recording-target').value);
 return query;
}
function contactAlias(item){return item.source_alias||item.source_name||'';}
function sourceLabel(item){
 const primary=item.source_callsign?item.source_callsign+' (DMR ID '+item.source_id+')':'DMR ID '+item.source_id;
 return [primary,contactAlias(item)].filter(Boolean).join(' · ');
}
function row(item){
 const tr=document.createElement('tr');
 const labels={disabled:'本地',pending:'待归档',archived:'已归档'};
 const at=new Date(item.created*1000).toLocaleString(document.documentElement.lang||'zh-CN',{hour12:false});
 const values=[at,'TS'+item.slot+' · '+(item.direction==='RF'?t('本地 RF'):t('网络 NET')),String(item.source_id),(item.private?t('私呼'):'TG')+' '+item.target_id,Number(item.audio_seconds).toFixed(1)+' s',t(labels[item.archive]||'状态未知')];
 for(const [index,value] of values.entries()){
  const cell=document.createElement('td');
  if(index===2){
   cell.className='recording-source';
   const callsign=document.createElement('strong');callsign.className='recording-callsign';callsign.textContent=item.source_callsign||'DMR ID '+item.source_id;cell.append(callsign);
   if(contactAlias(item)){const alias=document.createElement('span');alias.className='recording-contact';alias.textContent=contactAlias(item);cell.append(alias);}
   if(item.source_callsign){const id=document.createElement('small');id.className='recording-source-id';id.textContent='DMR ID '+item.source_id;cell.append(id);}
  }else cell.textContent=value;
  tr.append(cell);
 }
 const cell=document.createElement('td'),play=document.createElement('button');play.type='button';play.textContent=t('播放');
 play.addEventListener('click',()=>{
  const audio=$('recording-audio');document.querySelector('.recording-player').hidden=false;
  audio.pause();audio.src='/api/recordings/'+encodeURIComponent(item.id)+'/audio.wav';
  text('recording-playing',at+' · TS'+item.slot+' · '+sourceLabel(item)+' → '+(item.private?t('私呼'):'TG')+' '+item.target_id);
  audio.play().catch(()=>text('recording-error',t('无法播放，请检查登录或录音是否已清理。')));
 });
 cell.append(play);tr.append(cell);return tr;
}
async function refresh(append=false){
 const current=++version;loading=true;$('recording-more').disabled=true;text('recording-error','');
 try{
  const query=filters();if(append&&cursor)query.set('cursor',JSON.stringify(cursor));
  const value=await api('/api/recordings?'+query);
  if(current!==version)return;
  if(!append)$('recording-rows').replaceChildren();
  const fragment=document.createDocumentFragment();
  for(const item of value.items||[])fragment.append(row(item));
  $('recording-rows').append(fragment);cursor=value.next||null;
  $('recording-more').hidden=!cursor;$('recording-empty').hidden=$('recording-rows').children.length!==0;
 }catch(error){if(current===version)text('recording-error',error.name==='AbortError'?t('录音服务响应超时'):error.message);}
 finally{if(current===version){loading=false;$('recording-more').disabled=false;}}
}
async function status(){
 clearTimeout(statusTimer);
 try{
  const value=await api('/api/recordings/status');
  text('recording-status',t(typeof value.enabled==='boolean'?(value.enabled?'录音已启用':'录音已关闭'):'录音服务就绪，采集状态待确认'));
  if(value.incomplete_segments)text('recording-status',t('有未完成的录音，仅私有保留，未加入回放或归档。'));
  if(value.warning)text('recording-status',t(value.warning));
  text('recording-count',String(value.recordings||0)+' · '+amount(value.completed_bytes));
  text('recording-space',amount(value.free_bytes)+' / '+amount(value.total_bytes));
  text('recording-archive',String(value.pending_archive||0));
  text('recording-archive-status',window.DMRArchive.describe(value));
  $('recording-summary').hidden=false;
 }catch(error){
  text('recording-status',error.name==='AbortError'?t('录音服务响应超时'):error.message);
  text('recording-archive-status',window.DMRArchive.describe());
 }finally{if(!document.hidden)statusTimer=setTimeout(status,5000);}
}
$('recording-filters').addEventListener('submit',event=>{event.preventDefault();cursor=null;refresh();});
$('recording-refresh').addEventListener('click',()=>{status();cursor=null;refresh();});
$('recording-more').addEventListener('click',()=>{if(!loading)refresh(true);});
$('recording-audio').addEventListener('error',()=>text('recording-error',t('无法播放，请检查登录或录音是否已清理。')));
document.addEventListener('visibilitychange',()=>{
 clearTimeout(statusTimer);if(!document.hidden)status();
});
status();refresh();
})();
