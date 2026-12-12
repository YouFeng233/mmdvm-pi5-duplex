(()=>{
 const $=id=>document.getElementById(id),t=s=>window.DMRi18n?.t(s)||s;
 let receiptMemory='',csrf='',confirmation='',busy=false,finished=false,timer;
 const key='dmr_power_receipt';
 function saved(){try{return sessionStorage.getItem(key)||receiptMemory;}catch{return receiptMemory;}}
 function store(value){receiptMemory=value||'';try{value?sessionStorage.setItem(key,value):sessionStorage.removeItem(key);}catch{}}
 function message(value){$('power-state').textContent=t(value);}
 async function api(path,data){
  const abort=new AbortController(),timeout=setTimeout(()=>abort.abort(),8000);
  try{
   const response=await fetch(path,{method:data?'POST':'GET',cache:'no-store',headers:data?{'Content-Type':'application/json','X-DMR-CSRF':csrf}:{},body:data?JSON.stringify(data):undefined,signal:abort.signal});
   let value;try{value=await response.json();}catch{throw new Error(t('设备暂时不可用'));}
   if(response.status===401)DMRSession.sync(false);
   if(!response.ok){const error=new Error(t(value.error||'操作未完成'));error.httpStatus=response.status;throw error;}
   return value;
  }finally{clearTimeout(timeout);}
 }
 DMRSession.onLogout(()=>{
  if(!saved()&&!finished)return false;
  $('admin-login').hidden=false;
  $('power-prepare').disabled=true;
  return true;
 });
 function later(){clearTimeout(timer);if(!document.hidden&&!finished)timer=setTimeout(refresh,saved()?1500:5000);}
 async function recovery(){
  const receipt=saved();
  try{
   const value=await api('/api/power/recovery',{receipt});
   if(saved()!==receipt)return;
   if(value.phase==='recovered'&&value.boot_changed&&value.services_restored){
    store('');finished=true;message('树莓派已重启，网页和已启用的服务已恢复。请重新登录继续管理。');return;
   }
   if(value.phase==='failed'){
    store('');finished=true;message('重启未执行或未能确认，请重新登录后检查。');return;
   }
   message(value.phase==='prepared'?'正在提交重启请求，等待确认…':value.phase==='starting'?'设备已启动，正在等待服务恢复…':'正在重启树莓派，等待设备恢复…');
  }catch(error){
   if(saved()!==receipt)return;
   if(error.httpStatus===400){store('');finished=true;message(error.message);}
   else message('正在重启树莓派，等待设备恢复…');
  }finally{if(finished)DMRSession.recheck();}
 }
 async function refresh(){
  if(saved()){await recovery();later();return;}
  if(busy){later();return;}
  try{
   const session=await api('/api/session');
   if(!DMRSession.sync(session.authenticated===true))return;
   $('admin-login').hidden=session.authenticated;
   if(!session.authenticated){message('请先登录管理员');$('power-prepare').disabled=true;return;}
   csrf=session.csrf;
   const value=await api('/api/power');$('power-prepare').disabled=!value.can_prepare;
   message(value.can_prepare?'设备空闲，可以准备重启。':value.reason||'设备正在忙，请等待');
  }catch(error){$('power-prepare').disabled=true;message(error.message);}
  finally{later();}
 }
 $('power-prepare').addEventListener('click',async()=>{
  if(busy||$('power-prepare').disabled)return;busy=true;$('power-prepare').disabled=true;
  try{
   const value=await api('/api/power/prepare',{});confirmation=value.confirmation;
   $('power-confirm').dataset.receipt=value.receipt;$('power-confirm').showModal();
  }catch(error){message(error.message);}
  finally{busy=false;later();}
 });
 $('power-cancel').addEventListener('click',()=>{confirmation='';delete $('power-confirm').dataset.receipt;$('power-confirm').close();refresh();});
 $('power-confirm').addEventListener('cancel',()=>{confirmation='';delete $('power-confirm').dataset.receipt;});
 $('power-execute').addEventListener('click',async()=>{
  if(busy||!confirmation)return;busy=true;$('power-execute').disabled=true;
  const receipt=$('power-confirm').dataset.receipt;store(receipt);$('power-confirm').close();
  message('正在重启树莓派，等待设备恢复…');later();
  try{await api('/api/power/reboot',{confirmation});}
  catch(error){
   if(!finished&&error.httpStatus){store('');message(error.message);}
  }finally{confirmation='';delete $('power-confirm').dataset.receipt;busy=false;$('power-execute').disabled=false;later();}
 });
 document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!finished)refresh();else clearTimeout(timer);});
 refresh();
})();
