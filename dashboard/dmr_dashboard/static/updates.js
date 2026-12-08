"use strict";
(()=>{
 const $=id=>document.getElementById(id), t=value=>window.DMRi18n.t(value);
 const set=(id,value)=>{$(id).textContent=value;};
 let csrf="", timer=null, refreshing=false, submitting=false, online=false, maintenanceSeen=false;
 const stateText={idle:"等待选择版本",maintaining:"正在维护",succeeded:"安装已完成",recovered:"恢复已完成",failed:"更新任务失败",not_started:"任务尚未启动，可稍后重试",recovery_required:"需要检查本机恢复状态",unavailable:"维护服务不可用"};
 const phaseText={queued:"等待维护任务启动",preparing:"正在准备与备份",prepared:"候选版本已准备",activated:"正在检查新版本",committed:"正在完成更新",recovering:"正在恢复程序",unknown:"状态暂不可用"};
 function later(){clearTimeout(timer);timer=setTimeout(refresh,5000);}
 function unavailable(){online=false;$("install-release").disabled=true;$("fetch-release").disabled=true;set("update-message",t("暂时无法连接本机服务，正在自动重试…"));later();}
 function loggedOut(){clearTimeout(timer);csrf="";online=false;$("update-login").hidden=false;$("update-content").hidden=true;set("update-message",t(maintenanceSeen?"维护期间服务已重启，请重新登录查看结果。":"请先登录管理员"));}
 function render(data){
  if(data.state==="maintaining")maintenanceSeen=true;
  online=true;$("update-login").hidden=true;$("update-content").hidden=false;
  set("current-version",data.current_version||"—");
  set("runtime-state",t(data.runtime_ready&&data.service_ready?"已就绪":"尚未就绪"));
  set("trust-state",t(data.trust_ready?"已配置可信公钥":"尚未配置可信发布"));
  const label=t(stateText[data.state]||stateText.recovery_required)+(data.state==="maintaining"?" · "+t(phaseText[data.phase]||phaseText.unknown):"");
  set("job-state",label);set("update-message",label);
  const select=$("staged-release"), previous=select.value;select.replaceChildren();
  for(const release of data.staged||[]){const option=document.createElement("option");option.value=release.staged_id;option.textContent=release.version+" · "+t("发布序号")+" "+release.sequence;select.append(option);}
  if(!select.options.length){const option=document.createElement("option");option.value="";option.textContent=t("暂无可安装版本");select.append(option);}
  if([...select.options].some(option=>option.value===previous))select.value=previous;
  select.disabled=!data.can_install||!select.value||submitting;
  $("install-release").disabled=select.disabled;
  set("update-readiness",t(!data.runtime_ready||!data.service_ready?"需要先安装并验证维护组件。":!data.trust_ready?"管理员配置可信发布后，才能安装更新。":!(data.staged||[]).length?"当前没有可安装的暂存应用包。":"请选择需要安装的版本。"));
  set("channel-name",t(data.channel_ready?(data.channel_name==="stable"?"稳定版":"预览版"):"尚未配置发布渠道"));
  const downloaded=data.fetch_result;
  set("fetch-state",data.fetch_state==="downloading"?t("正在下载并校验…"):data.fetch_state==="failed"||downloaded?.ok===false?t("下载或校验失败，请重试"):downloaded?.no_update===true?t("当前没有可安装的新版本"):downloaded?.ok===true?downloaded.version+" · "+t("已下载并通过校验"):t("尚未下载"));
  $("fetch-release").disabled=!data.can_fetch||submitting;
  const result=data.last_result;
  set("last-update",result?(result.version?result.version+" · ":"")+t(result.installed?"安装已完成":result.kept_committed_program?"恢复已完成，保留新版本":"恢复已完成，使用旧版本"):t("暂无维护记录"));
 }
 async function session(){
  try{const response=await fetch("/api/session",{cache:"no-store"});if(!response.ok)throw Error();const info=await response.json();if(!info.authenticated){loggedOut();return false;}csrf=info.csrf||"";return true;}
  catch{unavailable();return false;}
 }
 async function refresh(){
  if(refreshing){later();return;}refreshing=true;clearTimeout(timer);
  try{if(!csrf&&!(await session()))return;
   const response=await fetch("/api/updates",{cache:"no-store"});if(response.status===401){loggedOut();return;}if(!response.ok)throw Error();render(await response.json());later();
  }catch{unavailable();}finally{refreshing=false;}
 }
 $("fetch-release").addEventListener("click",async()=>{
  if(submitting||!online||$("fetch-release").disabled)return;
  submitting=true;$("fetch-release").disabled=true;$("install-release").disabled=true;
  set("update-message",t("正在提交下载任务…"));
  try{const response=await fetch("/api/updates/fetch",{method:"POST",headers:{"Content-Type":"application/json","X-DMR-CSRF":csrf},body:"{}"});
   if(response.status===401){loggedOut();return;}const data=await response.json();if(!response.ok||!data.accepted)throw Error(data.error?t(data.error):t("下载任务未能提交"));
   set("update-message",t("正在下载并校验…"));
  }catch(error){set("update-message",error.message||t("下载任务未能提交"));}
  finally{submitting=false;later();}
 });
 $("refresh-update").addEventListener("click",refresh);
 $("install-update").addEventListener("submit",async event=>{
  event.preventDefault();if(submitting||!online||$("install-release").disabled)return;
  submitting=true;$("install-release").disabled=true;$("fetch-release").disabled=true;set("update-message",t("正在提交更新任务…"));
  try{const response=await fetch("/api/updates/install",{method:"POST",headers:{"Content-Type":"application/json","X-DMR-CSRF":csrf},body:JSON.stringify({staged_id:$("staged-release").value})});
   if(response.status===401){loggedOut();return;}const data=await response.json();if(!response.ok||!data.accepted)throw Error(data.error?t(data.error):t("更新任务未能提交"));
   maintenanceSeen=true;set("update-message",t("更新任务已提交，正在等待维护…"));
  }catch(error){set("update-message",error.message||t("更新任务未能提交"));}
  finally{submitting=false;later();}
 });
 document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh();});
 refresh();
})();
