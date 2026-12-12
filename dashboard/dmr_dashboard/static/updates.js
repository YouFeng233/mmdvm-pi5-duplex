"use strict";
(()=>{
 const $=id=>document.getElementById(id), t=value=>window.DMRi18n.t(value);
 const set=(id,value)=>{$(id).textContent=value;};
 let uploadId="", cancelUpload=false, currentSystemPlan="";
 let csrf="", timer=null, refreshing=false, submitting=false, online=false, maintenanceSeen=false;
 const stateText={idle:"等待选择版本",maintaining:"正在维护",succeeded:"安装已完成",recovered:"恢复已完成",failed:"更新任务失败",not_started:"任务尚未启动，可稍后重试",recovery_required:"需要检查本机恢复状态",unavailable:"维护服务不可用"};
 const phaseText={queued:"等待维护任务启动",preparing:"正在准备与备份",prepared:"候选版本已准备",activated:"正在检查新版本",committed:"正在完成更新",recovering:"正在恢复程序",unknown:"状态暂不可用"};
 function later(){clearTimeout(timer);timer=setTimeout(refresh,5000);}
 function unavailable(){online=false;$("install-release").disabled=true;$("fetch-release").disabled=true;set("update-message",t("暂时无法连接本机服务，正在自动重试…"));later();}
 function showLogin(){clearTimeout(timer);csrf="";online=false;$("update-login").hidden=false;$("update-content").hidden=true;set("update-message",t(maintenanceSeen?"维护期间服务已重启，请重新登录查看结果。":"请先登录管理员"));}
 function loggedOut(){if(DMRSession.sync(false))showLogin();}
 DMRSession.onLogout(()=>{
  if(!maintenanceSeen)return false;
  showLogin();
  return true;
 });
 function render(data){
  if(data.state==="maintaining")maintenanceSeen=true;
  online=true;$("update-login").hidden=true;$("update-content").hidden=false;
  set("current-version",data.current_version||"—");
  const device=data.device||{};
  set("device-model",device.model||t("未能识别硬件型号"));set("device-revision",[device.hardware_revision,device.architecture].filter(Boolean).join(" / ")||"—");
  set("device-system",device.os_name||"—");set("device-image",device.image_version||t("旧镜像未记录版本"));set("device-kernel",device.kernel||"—");set("device-modem",device.modem_firmware||t("暂无当前板卡固件证据"));
  set("runtime-state",t(data.runtime_ready&&data.service_ready?"已就绪":"尚未就绪"));
  set("trust-state",t(data.trust_ready?"已配置可信公钥":"尚未配置可信发布"));
  const label=t(stateText[data.state]||stateText.recovery_required)+(data.state==="maintaining"?" · "+t(phaseText[data.phase]||phaseText.unknown):"");
  set("job-state",label);set("update-message",label);
  const select=$("staged-release"), previous=select.value;select.replaceChildren();
  for(const release of data.staged||[]){const option=document.createElement("option");option.value=release.staged_id;option.textContent=release.version+" · "+t("发布序号")+" "+release.sequence+(release.includes_core?" · "+t("包含DMR核心"):"");option.dataset.core=release.includes_core?"true":"false";select.append(option);}
  if(!select.options.length){const option=document.createElement("option");option.value="";option.textContent=t("暂无可安装版本");select.append(option);}
  if([...select.options].some(option=>option.value===previous))select.value=previous;
  select.disabled=!data.can_install||!select.value||submitting;
  $("radio-confirm").hidden=select.selectedOptions[0]?.dataset.core!=="true";
  $("install-release").disabled=select.disabled||(!$("radio-confirm").hidden&&!$("confirm-radio").checked);
  set("update-readiness",t(!data.runtime_ready||!data.service_ready?"需要先安装并验证维护组件。":!data.trust_ready?"管理员配置可信发布后，才能安装更新。":!(data.staged||[]).length?"当前没有可安装的暂存应用包。":"请选择需要安装的版本。"));
  set("channel-name",t(data.channel_ready?(data.channel_name==="stable"?"稳定版":"预览版"):"尚未配置发布渠道"));
  const downloaded=data.fetch_result;
  set("fetch-state",data.fetch_state==="downloading"?t("正在下载并校验…"):data.fetch_state==="failed"||downloaded?.ok===false?t("下载或校验失败，请重试"):downloaded?.no_update===true?t("当前没有可安装的新版本"):downloaded?.ok===true?downloaded.version+" · "+t("已下载并通过校验"):t("尚未下载"));
  $("fetch-release").disabled=!data.can_fetch||submitting;
  $("upload-release").disabled=!data.can_upload||submitting;$("upload-file").disabled=submitting;
  const system=data.system_maintenance||{},job=system.job||{},plan=system.plan;
  currentSystemPlan=plan?.plan_id||"";
  const systemLabels={planning:"正在检查稳定软件源",planned:"系统更新计划已就绪",downloading:"正在下载系统包",installing:"正在安装系统包",succeeded:"系统维护已完成",failed:"系统维护失败，请重新检查",needs_attention:"系统包安装未完成，需要继续处理"};
  set("system-update-state",!system.supported?t("当前设备尚未适配系统维护"):t(systemLabels[job.phase]||"尚未检查"));
  const tbody=$("system-packages");tbody.replaceChildren();
  for(const pkg of plan?.packages||[]){const row=document.createElement("tr");for(const value of [pkg.package,pkg.previous||"—",pkg.version]){const cell=document.createElement("td");cell.textContent=value;row.append(cell);}tbody.append(row);}
  const available=data.maintenance_ready&&data.system_service_ready&&system.supported&&!data.system_task_active&&!data.upload_active&&!submitting;
  $("system-plan").disabled=!available||["downloading","installing","needs_attention"].includes(job.phase);
  $("system-install").disabled=!available||!plan?.packages?.length||!["planned","needs_attention","installing"].includes(job.phase)||(job.phase==="planned"&&Date.now()/1000>=plan.expires_at);
  $("system-install").textContent=t(job.phase==="needs_attention"?"继续未完成的系统更新":"按以上计划更新系统包");
  $("system-reboot").disabled=!online;
  set("system-reboot-note",job.reboot_required?t("需要重启设备才能完成更新；不会自动重启。"):plan?.reboot_expected?t("此计划预计需要重启，安装后可手动重启。"):plan&&!plan.packages.length?t("当前没有可用的系统更新"):"");
  const result=data.last_result;
  set("last-update",result?(result.version?result.version+" · ":"")+t(result.installed?"安装已完成":result.kept_committed_program?"恢复已完成，保留新版本":"恢复已完成，使用旧版本"):t("暂无维护记录"));
 }
 async function session(){
  try{const response=await fetch("/api/session",{cache:"no-store"});if(!response.ok)throw Error();const info=await response.json();if(!info.authenticated){loggedOut();return false;}if(!DMRSession.sync(true))return false;csrf=info.csrf||"";return true;}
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
  try{const response=await fetch("/api/updates/install",{method:"POST",headers:{"Content-Type":"application/json","X-DMR-CSRF":csrf},body:JSON.stringify({staged_id:$("staged-release").value,confirm_radio:$("confirm-radio").checked})});
   if(response.status===401){loggedOut();return;}const data=await response.json();if(!response.ok||!data.accepted)throw Error(data.error?t(data.error):t("更新任务未能提交"));
   maintenanceSeen=true;set("update-message",t("更新任务已提交，正在等待维护…"));
  }catch(error){set("update-message",error.message||t("更新任务未能提交"));}
  finally{submitting=false;later();}
 });
 async function post(path,data){
  const response=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-DMR-CSRF":csrf},body:JSON.stringify(data),signal:AbortSignal.timeout(60000)});
  if(response.status===401){loggedOut();throw Error(t("请先登录管理员"));}const value=await response.json();if(!response.ok||!value.ok)throw Error(t(value.error||"更新任务未能提交"));return value;
 }
 $("staged-release").addEventListener("change",()=>{$("confirm-radio").checked=false;refresh();});$("confirm-radio").addEventListener("change",refresh);
 $("cancel-upload").addEventListener("click",()=>{cancelUpload=true;$("cancel-upload").disabled=true;});
 $("upload-update").addEventListener("submit",async event=>{
  event.preventDefault();if(submitting||!online||$("upload-release").disabled)return;const file=$("upload-file").files[0];
  if(!file||!file.name.toLowerCase().endsWith(".zip")||!file.size||file.size>64*1024*1024){set("upload-state",t("请选择不超过64MiB的签名ZIP软件包"));return;}
  submitting=true;cancelUpload=false;$("upload-release").disabled=true;$("upload-file").disabled=true;$("cancel-upload").disabled=false;
  try{const started=await post("/api/updates/upload/begin",{bytes:file.size});uploadId=started.upload_id;
   for(let offset=0;offset<file.size;){if(cancelUpload)throw Error(t("上传已取消"));const block=new Uint8Array(await file.slice(offset,offset+started.chunk_bytes).arrayBuffer());const encoded=btoa(String.fromCharCode(...block));
    const result=await post("/api/updates/upload/chunk",{upload_id:uploadId,offset,data:encoded});offset=result.received_bytes;$("upload-progress").value=Math.floor(offset/file.size*100);set("upload-state",t("正在上传")+" "+$("upload-progress").value+"%");}
   if(cancelUpload)throw Error(t("上传已取消"));$("cancel-upload").disabled=true;set("upload-state",t("正在核对签名和硬件型号…"));
   const result=await post("/api/updates/upload/finish",{upload_id:uploadId});uploadId="";set("upload-state",result.version+" · "+t("校验通过，请在下方选择安装"));
  }catch(error){if(uploadId){try{await post("/api/updates/upload/cancel",{upload_id:uploadId});}catch{}uploadId="";}set("upload-state",error.message||t("上传或校验失败"));}
  finally{submitting=false;$("cancel-upload").disabled=true;refresh();}
 });
 for(const [id,action] of [["system-plan","plan"],["system-install","install"]])$(id).addEventListener("click",async()=>{
  if(submitting||!online||$(id).disabled)return;submitting=true;$(id).disabled=true;
  try{await post("/api/updates/system/"+action,action==="install"?{plan_id:currentSystemPlan}:{});set("system-update-state",t(action==="reboot"?"已请求重启，请稍后重新连接":"维护任务已提交"));}
  catch(error){set("system-update-state",error.message||t("更新任务未能提交"));}finally{submitting=false;later();}
 });
 $("system-reboot").addEventListener("click",()=>{location.href="/settings/power";});
 document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh();});
 refresh();
})();
