(()=>{
'use strict';
const $=id=>document.getElementById(id),t=text=>window.DMRi18n.t(text);
let csrf='',dirty=false,busy=false,timer=null,installed=false,pending=null;
function message(id,value){$(id).textContent=t(value);}
async function api(path,data){
 const abort=new AbortController(),timeout=setTimeout(()=>abort.abort(),data?70000:8000);
 try{
  const response=await fetch(path,{method:data?'POST':'GET',cache:'no-store',headers:data?{'Content-Type':'application/json','X-DMR-CSRF':csrf}:{},body:data?JSON.stringify(data):undefined,signal:abort.signal});
  if(response.status===401)DMRSession.sync(false);
  const value=await response.json();
  if(!response.ok||value.ok===false){const error=new Error(t(value.error||'录音设置未完成'));error.confirmed=true;throw error;}
  return value;
 }finally{clearTimeout(timeout);}
}
function select(values,value){
 const element=document.createElement('select');
 for(const [key,label] of values)element.add(new Option(t(label),key));
 element.value=String(value);return element;
}
function channel(item={slot:1,direction:'RF',target:'',private:false}){
 const row=document.createElement('tr');
 const slot=select([['1','TS1'],['2','TS2']],item.slot);slot.dataset.field='slot';
 const direction=select([['RF','RF 上行'],['NET','网络下行 NET']],item.direction);direction.dataset.field='direction';
 const target=document.createElement('input');target.type='text';target.inputMode='text';target.pattern='(?:[1-9][0-9]{0,7}|\\*)';target.maxLength=8;target.placeholder='* / TG';target.required=true;target.value=item.target;target.dataset.field='target';target.setAttribute('aria-label',t('目标 ID / TG'));
 const kind=select([['0','组呼'],['1','私呼']],item.private?'1':'0');kind.dataset.field='private';
 const remove=document.createElement('button');remove.type='button';remove.textContent=t('移除');remove.addEventListener('click',()=>{row.remove();dirty=true;});
 for(const element of [slot,direction,target,kind,remove]){const cell=document.createElement('td');cell.append(element);row.append(cell);}
 $('recording-channel-rows').append(row);
}
function populate(config){
 $('recording-enabled').checked=config.enabled;
 $('recording-nfs-enabled').checked=config.nfs_enabled;
 $('recording-nfs-directory').value=config.nfs_directory;
 $('recording-nfs-source').value=config.nfs_source||'';
 $('recording-directory').value=config.directory;
 $('recording-limit').value=String(config.limit_bytes/1e9);
 $('recording-days').value=String(config.retention_days);
 $('recording-free').value=String(config.min_free_bytes/1024**2);
 $('recording-channel-rows').replaceChildren();
 for(const item of config.channels)channel(item);
}
function settings(){
 const channels=[...$('recording-channel-rows').children].map(row=>{
  const read=name=>row.querySelector('[data-field="'+name+'"]').value;
  return {slot:Number(read('slot')),target:read('target').trim()==='*'?'*':Number(read('target')),direction:read('direction'),private:read('private')==='1'};
 });
 if($('recording-enabled').checked&&!channels.length)throw new Error(t('启用录音前请明确添加授权信道'));
 if($('recording-nfs-enabled').checked&&!$('recording-nfs-source').value)throw new Error(t('启用 NFS 归档前请填写预期挂载来源'));
 return {enabled:$('recording-enabled').checked,directory:$('recording-directory').value,
         nfs_enabled:$('recording-nfs-enabled').checked,nfs_directory:$('recording-nfs-directory').value,nfs_source:$('recording-nfs-source').value,
         limit_bytes:Math.round(Number($('recording-limit').value)*1e9),retention_days:Number($('recording-days').value),
         min_free_bytes:Math.round(Number($('recording-free').value)*1024**2),channels};
}
async function refresh(){
 clearTimeout(timer);
 try{
  const session=await api('/api/session');
  if(!DMRSession.sync(session.authenticated===true))return;
  $('admin-login').hidden=session.authenticated;
  if(!session.authenticated){message('recording-config-status','请先登录管理员');$('recording-config-fields').disabled=true;return;}
  csrf=session.csrf;
  const value=await api('/api/recording/settings');installed=value.installed===true;
  if(pending){
   const same=Object.keys(pending).every(key=>key==='channels'
    ?pending.channels.length===value.configuration.channels.length&&pending.channels.every((row,index)=>Object.keys(row).every(name=>row[name]===value.configuration.channels[index][name]))
    :pending[key]===value.configuration[key]);
   if(same){pending=null;dirty=false;message('recording-config-error','');}
  }
  $('recording-config-fields').disabled=!installed||busy;
  if(!dirty&&!busy)populate(value.configuration);
  $('recording-history').textContent=(value.previous_directories||[]).length?t('历史目录继续保留：')+value.previous_directories.join(' · '):'';
  $('recording-archive-status').textContent=window.DMRArchive.describe({...value,nfs_enabled:value.configuration.nfs_enabled});
  const active=value.busy_io===true||Number(value.active_writers||0)>0||Number(value.queued_frames||0)>0;
  $('recording-config-save').disabled=busy||active||value.starting===true||value.can_apply!==true||pending!==null;
  message('recording-config-status',value.warning||(active?'录音或维护正在进行，请等待当前段落完成':!installed?'录音组件尚未安装':value.starting?'录音服务正在启动或恢复':dirty?'录音设置尚未保存':value.configuration.enabled?'录音已启用':'录音已关闭'));
 }catch(error){
  $('recording-config-save').disabled=true;
  $('recording-archive-status').textContent=window.DMRArchive.describe();
  message('recording-config-status',error.name==='AbortError'?'录音服务响应超时':error.message);
 }
 finally{if(!document.hidden&&!busy)timer=setTimeout(refresh,5000);}
}
$('recording-config-form').addEventListener('input',()=>{dirty=true;});
$('recording-add-channel').addEventListener('click',()=>{
 if($('recording-channel-rows').children.length>=64){message('recording-config-error','录音授权列表最多64项');return;}
 channel();dirty=true;
});
$('recording-config-form').addEventListener('submit',async event=>{
 event.preventDefault();if(busy||!installed)return;
 message('recording-config-error','');
 let data;try{data=settings();}catch(error){message('recording-config-error',error.message);return;}
 pending=data;busy=true;clearTimeout(timer);$('recording-config-fields').disabled=true;message('recording-config-status','正在保存录音设置…');
 try{
  const value=await api('/api/recording/settings',data);dirty=false;pending=null;
  message('recording-config-status',value.starting?'录音服务正在启动或恢复':'录音设置已保存，电台服务未重启');
 }catch(error){if(error.confirmed)pending=null;message('recording-config-error',error.confirmed?error.message:'保存结果待确认，请刷新状态；不要重复提交。');}
 finally{busy=false;refresh();}
});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!busy)refresh();});
refresh();
})();
