"use strict";
let latest, filter="all", csrf="", setup=false, readinessReported=false;
const $=s=>document.querySelector(s);
const text=(s,v)=>{const el=$(s);if(el)el.textContent=v};
const metric=(v,suffix)=>v===null||v===undefined?"—":Number(v).toFixed(1)+suffix;
const fmtTime=t=>new Date(t*1000).toLocaleTimeString("zh-CN",{hour12:false,timeZone:latest?.system?.timezone||"UTC"});
function render(state){
 latest=state; $("#demo").hidden=!state.demo;
 const networks=Object.entries(state.networks||{}), connected=state.broker&&networks.some(([,n])=>n.state==="connected");
 text("#network",connected?"BrandMeister 已连接":state.broker?"网络未连接":"采集器未连接");
 $("#network").classList.toggle("online",connected);
 text("#clock",fmtTime(state.now||Date.now()/1000));
 for(const slot of [1,2]){
  const call=state.slots[String(slot)],root="#slot"+slot;
  const active=call?.status==="active"&&state.broker;
  $(root).classList.toggle("active",active);
  $(root).dataset.source=call?.source||"";
  text(root+" .state",active?(call.source==="rf"?"本地接收":"网络下行"):call?({stale:"数据过期",interrupted:"通话中断"}[call.status]||"上次通话"):"空闲");
  text(root+" .callsign",call?.callsign||"—");
  text(root+" .identity strong",call?.name|| (call?"名称未收录":"尚无通话"));
  text(root+" .dmr-id",call?"DMR ID "+call.dmr_id:"DMR ID —");
  const location=call?[call.country||"国家／地区未收录",call.city].filter(Boolean).join(" · "):"";
  text(root+" .identity span",location);
  $(root+" .identity strong").title=call?.name||"";$(root+" .identity span").title=location;
  text(root+" .target",call? (call.group?"TG ":"私呼 ")+call.target:"TG —");
  text(root+" .source",call?(call.source==="rf"?"本地 RF":"网络 NET"):"—");
  text(root+" .duration",call?Number(call.duration).toFixed(1)+" s":"—");
  text(root+" .ber",metric(call?.ber,"%"));text(root+" .loss",metric(call?.loss,"%"));text(root+" .rssi",metric(call?.rssi," dBm"));
 }
 const history=(state.history||[]).filter(c=>filter==="all"||c.source===filter);
 const tbody=$("#history");tbody.replaceChildren();
 for(const call of history){
  const row=document.createElement("tr");
  for(const value of [fmtTime(call.started),call.callsign+" · "+call.dmr_id,[call.name,call.country].filter(Boolean).join(" · ")||"—","TS"+call.slot,(call.group?"TG ":"私呼 ")+call.target,call.source==="rf"?"RF":"NET",Number(call.duration).toFixed(1)+" s",metric(call.ber,"%")]){
   const cell=document.createElement("td");cell.textContent=value;row.append(cell);
  }tbody.append(row);
 }
 $("#empty").hidden=history.length>0;
 text("#modem","Modem · "+(state.modem?.description||"等待连接"));
 const sys=state.system||{};
 text("#system",[sys.architecture,sys.kernel,sys.timezone,sys.ntp_synchronized===true?"NTP 已同步":sys.ntp_synchronized===false?"NTP 未同步":"校时状态未知",sys.temperature===null||sys.temperature===undefined?null:sys.temperature.toFixed(0)+"°C", "DMR Desk "+(sys.dashboard_version||"")].filter(Boolean).join(" · "));
 text("#admin-version","面板版本："+(sys.dashboard_version||"未知"));
}
async function poll(){try{const r=await fetch("/api/state",{cache:"no-store"});if(!r.ok)throw Error();render(await r.json());$("#connection").hidden=true;if(!readinessReported){document.documentElement.dataset.dmrReady="1";readinessReported=true;}}catch{$("#connection").hidden=false;text("#network","面板离线");$("#network").classList.remove("online");for(const slot of [1,2]){$("#slot"+slot).classList.remove("active");text("#slot"+slot+" .state","数据过期");}}finally{setTimeout(poll,1000)}}
document.querySelectorAll("[data-filter]").forEach(button=>button.addEventListener("click",()=>{filter=button.dataset.filter;document.querySelectorAll("[data-filter]").forEach(b=>b.classList.toggle("selected",b===button));if(latest)render(latest)}));
async function api(path,body){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-DMR-CSRF":csrf},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error||"请求失败");return data}
async function openAdmin(provided=null){text("#auth-error","");$("#admin").showModal();try{const info=provided||await (await fetch("/api/session")).json();setup=info.setup_required;csrf=info.csrf||"";$("#login-form").hidden=info.authenticated;$("#admin-content").hidden=!info.authenticated;if(info.authenticated)await loadSettings();text("#login-submit",setup?"创建管理员":"登录");text("#auth-note",setup?"首次使用：创建独立的 Web 管理员，密码至少 12 个字符。SSH 系统账户不受影响。":"修改配置需要管理员验证，主页无需登录。")}catch{text("#auth-error","无法读取登录状态")}}
$("#settings").addEventListener("click",()=>openAdmin());
async function firstOpen(){try{const info=await (await fetch("/api/session")).json();if(info.setup_required && info.lan_setup_enabled)await openAdmin(info);}catch{}}
firstOpen();
$("#close-admin").addEventListener("click",()=>$("#admin").close());
$("#close-authenticated").addEventListener("click",()=>$("#admin").close());
$("#login-form").addEventListener("submit",async event=>{event.preventDefault();text("#auth-error","");try{const body={username:$("#username").value,password:$("#password").value};if(setup)await api("/api/bootstrap",body);const result=await api("/api/login",body);csrf=result.csrf;$("#password").value="";$("#login-form").hidden=true;$("#admin-content").hidden=false;await loadSettings();}catch(error){text("#auth-error",error.message)}});
$("#logout").addEventListener("click",async()=>{try{await api("/api/logout",{});csrf="";$("#password").value="";$("#admin").close()}catch(error){text("#auth-error",error.message)}});
poll();

async function loadSettings(){
 const form=$("#settings-form");$("#save-settings").disabled=true;text("#settings-error","");
 try{
  const response=await fetch("/api/settings");const data=await response.json();
  if(!response.ok||!data.ok)throw Error(data.error||"读取配置失败");
  for(const [name,value] of Object.entries(data.settings)){
   const field=form.elements.namedItem(name);if(!field||name==="hotspot_password")continue;
   if(field.type==="checkbox")field.checked=Boolean(value);
   else field.value=name.endsWith("_frequency")?(value/1000000).toFixed(6):value;
  }
  form.elements.namedItem("hotspot_password").value="";
  text("#settings-status",data.settings.hotspot_password_set?"本机配置已读取。热点密码留空时保持原值。":"首次配置：填写身份与频率，启用网络前填写热点密码。");
  $("#save-settings").disabled=false;
 }catch(error){text("#settings-status",error.message)}
}
$("#settings-form").addEventListener("submit",async event=>{
 event.preventDefault();$("#save-settings").disabled=true;text("#settings-error","");text("#settings-status","正在应用配置，请等待本机服务响应…");
 const form=event.currentTarget,data={};
 for(const field of form.elements){
  if(!field.name)continue;
  if(field.name==="hotspot_password"&&!field.value)continue;
  if(field.type==="checkbox")data[field.name]=field.checked;
  else if(field.name.endsWith("_frequency"))data[field.name]=Math.round(Number(field.value)*1000000);
  else if(["dmr_id","essid","color_code","uart_speed","master_port"].includes(field.name))data[field.name]=Number(field.value);
  else data[field.name]=field.value;
 }
 try{const result=await api("/api/settings",data);if(!result.ok)throw Error(result.error||"应用失败");text("#settings-status",result.dry_run?"模拟环境已验证并保存，未操作真实服务。":"设置已保存，本机 DMR 服务已重新启动。");form.elements.namedItem("hotspot_password").value="";}
 catch(error){text("#settings-error",error.message);text("#settings-status","设置未确认成功，请核对后重试。")}
 finally{$("#save-settings").disabled=false}
});
