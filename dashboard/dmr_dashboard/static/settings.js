"use strict";
const t=value=>window.DMRi18n.t(value);
let csrf="",setup=false,masters=[],savedMaster="";
const setupRoute=/^\/setup\/?$/.test(location.pathname);
let setupStep=0,appliedCountry="",wifiJoined=false,deviceConfigured=false,contactsPending=false;
const $=s=>document.querySelector(s);
const text=(s,v)=>{const el=$(s);if(el)el.textContent=v};
async function session(){
 try{const r=await fetch("/api/session");if(!r.ok)throw Error();const info=await r.json();
 if(info.authenticated&&!setupRoute){
  const destinations=new Map([["sip","/settings/sip"],["updates","/settings/updates"],["power","/settings/power"],
   ["remote","/settings/remote"],["recording","/settings/recording"],["recordings","/recordings"]]);
  const next=destinations.get(new URLSearchParams(location.search).get("next"));
  if(next){location.replace(next);return;}
 }
 if(!DMRSession.sync(info.authenticated===true))return;
 setup=info.setup_required;csrf=info.csrf||"";if(!info.authenticated)$("#privacy-key").value="";$("#login-form").hidden=info.authenticated;$("#admin-content").hidden=!info.authenticated;
 text("#login-submit",setup?t("创建 Web 管理员"):t("登录"));text("#auth-note",setup?t("首次使用：创建 Web 管理员，密码至少 12 个字符。系统 SSH 账号保持不变。"):t("修改配置需要管理员验证，主页无需登录。"));
 if(setupRoute&&!info.authenticated)showSetupStep(0);
 if(info.authenticated){await loadSettings();await diagnostics();await Promise.all([loadWifi(),loadContacts(),loadPrivacy()]);}}
 catch{text("#auth-error",t("无法读取登录状态"))}
}
$("#login-form").addEventListener("submit",async event=>{event.preventDefault();text("#auth-error","");try{const body={username:$("#username").value,password:$("#password").value};if(setup)await api("/api/bootstrap",body);await api("/api/login",body);$("#password").value="";DMRSession.notify();await session();}catch(error){text("#auth-error",error.message)}});
$("#logout").addEventListener("click",async()=>{try{await api("/api/logout",{});DMRSession.notify();location.replace("/settings");}catch(error){text("#settings-error",error.message)}});
function savedPassword(saved){text("#password-state",saved?t("✓ 热点密码已保存，留空保留；不会回显明文。"):t("尚未保存热点密码"));$("[name=hotspot_password]").placeholder=saved?t("已保存，留空保留"):t("输入 BrandMeister SelfCare 的 Hotspot Security 密码");}
async function loadMasters(){
 const form=$("#settings-form");savedMaster=form.elements.master.value;
 try{const r=await fetch("/api/masters");if(r.status===401)DMRSession.sync(false);if(!r.ok)throw Error();const data=await r.json();masters=data.masters||[];masters.sort((a,b)=>(a.latency_ms??Infinity)-(b.latency_ms??Infinity)||a.id-b.id);
 const select=$("#master-select");select.replaceChildren();let selected=false;
 for(const master of masters){const opt=document.createElement("option");opt.value=master.host;opt.textContent="BM "+master.id+" · "+master.country+" · "+(master.latency_ms!=null?master.latency_ms+" ms":master.probe==="no_reply"?t("ICMP 未响应"):master.probe==="unavailable"?t("无法测量"):t("正在测量"));if([master.host,master.address].includes(savedMaster)){opt.selected=true;selected=true;opt.value=savedMaster;}select.append(opt);}
 const custom=document.createElement("option");custom.value="custom";custom.textContent=t("自定义服务器");custom.selected=!selected;select.append(custom);
 $("#custom-master").hidden=selected;
 text("#master-status",data.updated?t("树莓派最近测速：")+new Date(data.updated*1000).toLocaleString(window.DMRi18n.locale)+(data.measuring?t(" · 更新中"):""):t("服务器目录已载入，正在等待树莓派首轮测速。"));
 }catch{text("#master-status",t("服务器目录暂不可用，可填写自定义服务器。"));$("#custom-master").hidden=false;}
}
$("#master-select").addEventListener("change",event=>{const custom=event.target.value==="custom";$("#custom-master").hidden=!custom;$("[name=master]").value=custom?savedMaster:event.target.value;});
async function diagnostics(){
 try{const r=await fetch("/api/state");if(!r.ok)throw Error();const s=await r.json(),m=s.modem||{},sys=s.system||{},n=s.networks?.BrandMeister||{};
 const problems={connection_evidence_unavailable:t("诊断记录不足，通信状态未知"),diagnostics_unavailable:t("无法读取诊断，通信状态未知"),freq:t("设频被板卡拒绝"),config:t("板卡拒绝初始化参数"),no_version:t("未收到板卡版本应答"),protocol:t("不支持的板卡协议")};
 text("#diag-board",!s.broker?t("采集器未连接，不能确认"):s.services?.host!=="active"?t("Host 未运行，等待初始化"):m.open?t("通信成功 · 初始化完成"):m.problem?(problems[m.problem]||m.problem):t("等待 Host 初始化应答"));
 text("#diag-firmware",m.description||t("尚未收到固件版本"));
 text("#diag-network",n.state==="connected"&&s.broker?t("BrandMeister 已连接"):n.reason==="auth"?t("BrandMeister 认证失败"):n.reason==="closed"?t("服务器关闭连接（请核对上报配置与服务器日志）"):t("未连接 / 连接中"));
 text("#setup-finish-status",(m.open&&s.services?.host==="active"?t("板卡已初始化"):t("板卡初始化尚待确认"))+" · "+(n.state==="connected"&&s.broker?t("BrandMeister 已连接"):t("BrandMeister 尚未连接或未启用")));
 text("#diag-system",(sys.temperature==null?t("温度未知"):sys.temperature.toFixed(1)+" °C")+" · "+(sys.fan_rpm===undefined?t("风扇转速未知"):sys.fan_rpm+" RPM")+(sys.fan_state===undefined?"":t(" · 档位 ")+sys.fan_state+"/"+sys.fan_max_state));
 }catch{text("#diag-board",t("无法读取诊断状态"));}
}
$("#refresh-diagnostics").addEventListener("click",async()=>{await diagnostics();try{const r=await fetch("/api/settings");const d=await r.json();text("#diag-uart",d.uart_present?t("设备存在（尚不代表板卡通信成功）"):t("串口设备不存在"));}catch{}});
setInterval(()=>{if(!$("#admin-content").hidden)diagnostics();},5000);
setInterval(()=>{if(!$("#admin-content").hidden)loadMasters();},30000);
async function api(path,body){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-DMR-CSRF":csrf},body:JSON.stringify(body)});if(r.status===401)DMRSession.sync(false);const data=await r.json();if(!r.ok)throw Error(t(data.error||"请求失败"));return data}
async function loadSettings(){
 const form=$("#settings-form");$("#save-settings").disabled=true;text("#settings-error","");
 try{
  const response=await fetch("/api/settings");if(response.status===401)DMRSession.sync(false);const data=await response.json();
  if(!response.ok||!data.ok)throw Error(t(data.error||"读取配置失败"));
  deviceConfigured=data.configured===true;
  if(!setupRoute&&data.configured===false){location.replace("/setup");return;}
  text("#oled-status",t(data.oled_status?.message||"等待 OLED 服务状态"));
  savedPassword(data.settings.hotspot_password_set);text("#diag-uart",data.uart_present?t("设备存在（尚不代表板卡通信成功）"):t("串口设备不存在"));
  for(const [name,value] of Object.entries(data.settings)){
   const field=form.elements.namedItem(name);if(!field||name==="hotspot_password")continue;
   if(field.type==="checkbox")field.checked=Boolean(value);
   else if(name==="rf_whitelist_ids")field.value=value.join("\n");
   else field.value=name.endsWith("_frequency")?(value/1000000).toFixed(6):value;
  }
  form.elements.namedItem("hotspot_password").value="";
  text("#settings-status",data.settings.hotspot_password_set?t("本机配置已读取。热点密码留空时保持原值。"):t("首次配置：填写身份与频率，启用网络前填写热点密码。"));
  await loadMasters();
  $("#save-settings").disabled=false;
  if(setupRoute)showSetupStep(deviceConfigured?3:1);
 }catch(error){text("#settings-status",error.message)}
}
$("#settings-form").addEventListener("submit",async event=>{
 event.preventDefault();$("#save-settings").disabled=true;text("#settings-error","");text("#settings-status",t("正在应用配置，请等待本机服务响应…"));
 const form=event.currentTarget,data={};
 for(const field of form.elements){
  if(!field.name)continue;
  if(field.name==="hotspot_password"&&!field.value)continue;
  if(field.name==="rf_whitelist_ids")data[field.name]=field.value.trim()?field.value.trim().split(/[\s,;，；]+/).map(item=>/^\d+$/.test(item)?Number(item):null):[];
  else if(field.type==="checkbox")data[field.name]=field.checked;
  else if(field.name.endsWith("_frequency"))data[field.name]=Math.round(Number(field.value)*1000000);
  else if(["dmr_id","essid","color_code","uart_speed","master_port","oled_bus","oled_rotation","oled_brightness"].includes(field.name))data[field.name]=Number(field.value);
  else data[field.name]=field.value;
 }
 try{const result=await api("/api/settings",data);if(!result.ok)throw Error(result.error||t("应用失败"));text("#settings-status",result.dry_run?t("模拟环境已验证并保存，未操作真实服务。"):result.radio_restarted?t("设置已保存，本机 DMR 服务已重新启动。"):result.oled_restarted?t("小屏设置已保存。"):result.fan_applied?t("散热配置已保存并应用。"):t("设置已保存。"));savedPassword(result.settings?.hotspot_password_set);form.elements.namedItem("hotspot_password").value="";setTimeout(refreshOledStatus,1000);if(setupRoute){deviceConfigured=true;showSetupStep(3);diagnostics();loadContacts();}}
 catch(error){text("#settings-error",t(error.message));text("#settings-status",t("设置未确认成功，请核对后重试。"))}
 finally{$("#save-settings").disabled=false}
});

async function refreshOledStatus(){try{const r=await fetch("/api/settings");const data=await r.json();if(!r.ok)throw Error();text("#oled-status",t(data.oled_status?.message||"等待 OLED 服务状态"));}catch{text("#oled-status",t("无法读取小屏状态，请确认管理登录状态。"));}}
$("#refresh-oled").addEventListener("click",refreshOledStatus);

async function loadContacts(){
 try{
  const r=await fetch("/api/contacts"),d=await r.json();if(!r.ok)throw Error();
  const m=d.metadata||{};contactsPending=!m.rows||d.updating||d.retry_scheduled;
  const value=m.rows?m.rows.toLocaleString()+t(" 条资料 · 最近更新 ")+new Date(m.updated*1000).toLocaleString(window.DMRi18n.locale)+(d.updating?t(" · 正在更新"):d.last_failed?t(" · 上次更新失败，保留原资料"):""):
   d.updating?t("正在后台下载联系人资料，完成后自动显示呼号和姓名。"):
   d.last_failed||d.retry_scheduled?t("联系人下载暂未成功，后台会自动重试，不影响热点使用。"):
   t("联系人资料尚未就绪，后台会在联网后自动下载。");
  text("#contacts-status",value);text("#setup-contacts-status",value);
 }catch{contactsPending=true;text("#contacts-status",t("无法读取联系人资料状态"));text("#setup-contacts-status",t("无法读取联系人资料状态"));}
}
setInterval(()=>{if(!$("#admin-content").hidden&&contactsPending)loadContacts();},5000);

$("#update-contacts").addEventListener("click",async()=>{const button=$("#update-contacts");button.disabled=true;try{await api("/api/contacts/update",{});text("#contacts-status",t("已请求立即更新；新资料下载和校验完成前继续使用原资料。"));setTimeout(loadContacts,10000);}catch(error){text("#contacts-status",t(error.message));}finally{setTimeout(()=>button.disabled=false,10000);}});
$("#enable-wifi").addEventListener("click",async()=>{const b=$("#enable-wifi");b.disabled=true;try{const d=await api("/api/wifi/enable",{country:$("#wifi-country").value});wifiList(d);text("#wifi-status",t("无线已启用，可扫描并选择网络。"));setTimeout(loadWifi,3000);}catch(error){text("#wifi-status",t(error.message));}finally{b.disabled=false;}});
function wifiList(data){if(data.radio_enabled===false)appliedCountry="";else if(data.radio_enabled&&data.country)appliedCountry=data.country;const select=$("#wifi-networks");select.replaceChildren();const manual=document.createElement("option");manual.value="";manual.textContent=t("手动填写 / 隐藏网络");select.append(manual);for(const n of data.networks||[]){const opt=document.createElement("option");opt.value=n.ssid;opt.textContent=(n.active?"● ":"")+n.ssid+" · "+n.signal+"% · "+(n.security||t("开放网络"));select.append(opt);}if(data.country)$("#wifi-country").value=data.country;text("#wifi-status",data.radio_enabled===false?t("Wi-Fi 已关闭，请先选择实际国家／地区并启用。"):(data.networks||[]).length+t(" 个可见网络 · 选择后填写密码连接。"));}
async function loadWifi(){try{const r=await fetch("/api/wifi");const d=await r.json();if(!r.ok||!d.ok)throw Error(d.error||t("无法读取无线接口"));wifiList(d);}catch(error){text("#wifi-status",t(error.message));}}
$("#scan-wifi").addEventListener("click",async()=>{const b=$("#scan-wifi");b.disabled=true;text("#wifi-status",t("正在扫描…"));try{wifiList(await api("/api/wifi/scan",{}));}catch(error){text("#wifi-status",t(error.message));}finally{b.disabled=false;}});
$("#wifi-networks").addEventListener("change",event=>{wifiJoined=false;if(event.target.value){$("#wifi-ssid").value=event.target.value;$("#wifi-hidden").checked=false;}});
$("#wifi-form").addEventListener("submit",async event=>{event.preventDefault();const b=$("#save-wifi");b.disabled=true;text("#wifi-status",t("正在保存并连接网络，地址可能变化…"));try{const result=await api("/api/wifi",{ssid:$("#wifi-ssid").value,password:$("#wifi-password").value,hidden:$("#wifi-hidden").checked});$("#wifi-password").value="";wifiJoined=true;text("#wifi-status",result.dry_run?t("模拟配置已验证，未改变真实网络。"):t(result.message));}catch(error){text("#wifi-status",t(error.message)+t("；若网页已断开，请在路由器核对地址。"));}finally{b.disabled=false;}});

function showSetupStep(step){
 if(!setupRoute)return;
 setupStep=step;document.documentElement.dataset.setupStep=["account","network","radio","done"][step];
 $("#setup-guide").hidden=false;
 const titles=[setup?t("创建 Web 管理员"):t("登录并继续首次配置"),t("手动设置网络与地区"),t("配置电台、散热与 OLED"),t("首次配置完成")];
 text("#setup-heading",titles[step]);
 text("#setup-note",[t("系统账户已经准备好。这里创建独立的 Web 管理员。"),t("先选择继续使用有线，或手动配置无线地区和网络。"),t("填写电台身份和连接参数，选择风扇与小屏选项，再保存完成。"),t("配置已保存在本机，完整管理页随时可以修改。 ")][step]);
 document.querySelectorAll("#setup-progress li").forEach((li,i)=>{li.classList.toggle("current",i===step);li.classList.toggle("finished",i<step);if(i===step)li.setAttribute("aria-current","step");else li.removeAttribute("aria-current");});
 $("#setup-network-options").hidden=step!==1;
 $("#settings-form").hidden=step!==2;
 $("#contacts-section").hidden=step!==2;
 $("#privacy-section").hidden=true;
 $("#wifi-section").hidden=step!==1||$("#setup-network-mode").value!=="wifi";
 $("#setup-navigation").hidden=step!==1&&step!==2;
 $("#setup-back").hidden=step!==2;$("#setup-next").hidden=step!==1;
 $("#setup-done").hidden=step!==3;
 text("#save-settings",t("保存并完成首次设置"));text("#setup-error","");
}
$("#setup-network-mode").addEventListener("change",()=>showSetupStep(setupStep));
$("#setup-back").addEventListener("click",()=>showSetupStep(1));
$("#setup-restart").addEventListener("click",()=>showSetupStep(1));
$("#setup-next").addEventListener("click",()=>{
 if($("#setup-network-mode").value==="wifi"){
  const country=$("#wifi-country").value;
  if(!country){text("#setup-error",t("请选择设备实际使用的国家／地区。"));return;}
  if(appliedCountry!==country){text("#setup-error",t("请先应用所选地区并启用 Wi-Fi，或选择继续使用有线网络。"));return;}
  if($("#wifi-ssid").value&&!wifiJoined){text("#setup-error",t("已填写 SSID，请先保存并连接 Wi-Fi，或选择继续使用有线网络。"));return;}
 }
 showSetupStep(2);window.scrollTo(0,0);
});
$("#wifi-ssid").addEventListener("input",()=>wifiJoined=false);
$("#wifi-password").addEventListener("input",()=>wifiJoined=false);
$("#wifi-hidden").addEventListener("change",()=>wifiJoined=false);
async function loadCountryChoices(){
 const select=$("#wifi-country"),previous=select.value;
 try{const r=await fetch("/country-codes.json");if(!r.ok)throw Error();const countries=await r.json(),codes=[...new Set(Object.values(countries))].filter(c=>/^[a-z]{2}$/.test(c)).map(c=>c.toUpperCase());
  const names=typeof Intl.DisplayNames==="function"?new Intl.DisplayNames([window.DMRi18n.locale],{type:"region"}):null;
  codes.sort((a,b)=>(names?.of(a)||a).localeCompare(names?.of(b)||b,window.DMRi18n.locale));
  const preferred=["AU","CN"],ordered=[...preferred,...codes.filter(c=>!preferred.includes(c))];select.replaceChildren();
  const empty=document.createElement("option");empty.value="";empty.textContent=t("请选择实际使用国家／地区");select.append(empty);
  for(const code of ordered){const option=document.createElement("option");option.value=code;option.textContent=(names?.of(code)||code)+"（"+code+"）";select.append(option);}
  select.value=previous;
 }catch{/* The bundled common-region options remain usable if the directory cannot load. */}
}
if(setupRoute)showSetupStep(0);
loadCountryChoices().finally(session);

$("#whitelist-add-local").addEventListener("click",()=>{
 const form=$("#settings-form"),id=form.elements.dmr_id.value.trim(),field=form.elements.rf_whitelist_ids;
 if(!/^\d+$/.test(id)||Number(id)<1||Number(id)>16777215){text("#settings-error",t("请先填写有效的本机 DMR ID"));return;}
 const ids=field.value.trim().split(/[\s,;，；]+/).filter(Boolean);if(!ids.includes(id))ids.push(id);field.value=ids.join("\n");
});

function privacyState(data){
 $("#privacy-enabled").checked=data.enabled===true;$("#privacy-key-id").value=data.key_id??1;
 $("#privacy-key").value="";$("#privacy-delete").checked=false;
 $("#privacy-fields").disabled=!(data.capable||data.enabled||data.key_present);
 $("#privacy-key").disabled=!data.capable;$("#privacy-key-id").disabled=!data.capable;
 $("#privacy-enabled").disabled=!data.capable&&!data.enabled;
 const status=data.recovery_required?t("加密配置等待恢复"):!data.capable?t("当前核心不支持受保护的射频加密配置"):data.enabled?t("射频加密已开启（实验）"):t("射频加密已关闭");
 text("#privacy-status",status+" · "+(data.key_valid?t("密钥已保存，留空保留"):data.key_present?t("已保存密钥无效；请替换或明确删除"):t("尚未保存射频密钥")));
}
async function loadPrivacy(){
 try{const r=await fetch("/api/privacy");const data=await r.json();if(!r.ok||!data.ok)throw Error(data.error||"无法读取加密状态");privacyState(data);}
 catch(error){$("#privacy-fields").disabled=true;text("#privacy-status",t(error.message));}
}
$("#privacy-delete").addEventListener("change",event=>{if(event.target.checked){$("#privacy-enabled").checked=false;$("#privacy-key").value="";}});
$("#privacy-form").addEventListener("submit",async event=>{
 event.preventDefault();const button=$("#save-privacy");button.disabled=true;text("#privacy-status",t("正在保存加密配置…"));
 try{const data=await api("/api/privacy",{enabled:$("#privacy-enabled").checked,key_id:Number($("#privacy-key-id").value),key_hex:$("#privacy-key").value.trim(),delete_key:$("#privacy-delete").checked});privacyState(data);text("#privacy-status",t(data.unchanged?"加密配置没有变化。":data.host_restarted?"加密设置已保存，Host 已重新启动。":"加密设置已保存；Host 保持原先的停止状态。"));}
 catch(error){if(error.message===t("已恢复先前加密配置，请刷新后重新保存"))await loadPrivacy();text("#privacy-status",t(error.message));}
 finally{button.disabled=false;}
});
