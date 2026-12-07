"use strict";
let csrf="",setup=false,masters=[],savedMaster="";
const $=s=>document.querySelector(s);
const text=(s,v)=>{const el=$(s);if(el)el.textContent=v};
async function session(){
 try{const r=await fetch("/api/session");const info=await r.json();setup=info.setup_required;csrf=info.csrf||"";$("#login-form").hidden=info.authenticated;$("#admin-content").hidden=!info.authenticated;
 text("#login-submit",setup?"创建 Web 管理员":"登录");text("#auth-note",setup?"首次使用：创建 Web 管理员，密码至少 12 个字符。系统 SSH 账号保持不变。":"修改配置需要管理员验证，主页无需登录。");
 if(info.authenticated){await loadSettings();await diagnostics();}}
 catch{text("#auth-error","无法读取登录状态")}
}
$("#login-form").addEventListener("submit",async event=>{event.preventDefault();text("#auth-error","");try{const body={username:$("#username").value,password:$("#password").value};if(setup)await api("/api/bootstrap",body);await api("/api/login",body);$("#password").value="";await session();}catch(error){text("#auth-error",error.message)}});
$("#logout").addEventListener("click",async()=>{try{await api("/api/logout",{});await session();}catch(error){text("#settings-error",error.message)}});
function savedPassword(saved){text("#password-state",saved?"✓ 热点密码已保存，留空保留；不会回显明文。":"尚未保存热点密码");$("[name=hotspot_password]").placeholder=saved?"已保存，留空保留":"输入 BrandMeister SelfCare 的 Hotspot Security 密码";}
async function loadMasters(){
 const form=$("#settings-form");savedMaster=form.elements.master.value;
 try{const r=await fetch("/api/masters");if(!r.ok)throw Error();const data=await r.json();masters=data.masters||[];masters.sort((a,b)=>(a.latency_ms??Infinity)-(b.latency_ms??Infinity)||a.id-b.id);
 const select=$("#master-select");select.replaceChildren();let selected=false;
 for(const master of masters){const opt=document.createElement("option");opt.value=master.host;opt.textContent="BM "+master.id+" · "+master.country+" · "+(master.latency_ms!=null?master.latency_ms+" ms":master.probe==="no_reply"?"ICMP 未响应":master.probe==="unavailable"?"无法测量":"正在测量");if([master.host,master.address].includes(savedMaster)){opt.selected=true;selected=true;opt.value=savedMaster;}select.append(opt);}
 const custom=document.createElement("option");custom.value="custom";custom.textContent="自定义服务器";custom.selected=!selected;select.append(custom);
 $("#custom-master").hidden=selected;
 text("#master-status",data.updated?"树莓派最近测速："+new Date(data.updated*1000).toLocaleString("zh-CN")+(data.measuring?" · 更新中":""):"服务器目录已载入，正在等待树莓派首轮测速。");
 }catch{text("#master-status","服务器目录暂不可用，可填写自定义服务器。");$("#custom-master").hidden=false;}
}
$("#master-select").addEventListener("change",event=>{const custom=event.target.value==="custom";$("#custom-master").hidden=!custom;$("[name=master]").value=custom?savedMaster:event.target.value;});
async function diagnostics(){
 try{const r=await fetch("/api/state");if(!r.ok)throw Error();const s=await r.json(),m=s.modem||{},sys=s.system||{},n=s.networks?.BrandMeister||{};
 const problems={freq:"设频被板卡拒绝",config:"板卡拒绝初始化参数",no_version:"未收到板卡版本应答",protocol:"不支持的板卡协议"};
 text("#diag-board",!s.broker?"采集器未连接，不能确认":s.services?.host!=="active"?"Host 未运行，等待初始化":m.open?"通信成功 · 初始化完成":m.problem?(problems[m.problem]||m.problem):"等待 Host 初始化应答");
 text("#diag-firmware",m.description||"尚未收到固件版本");
 text("#diag-network",n.state==="connected"&&s.broker?"BrandMeister 已连接":n.reason==="auth"?"BrandMeister 认证失败":n.reason==="closed"?"服务器关闭连接（请核对上报配置与服务器日志）":"未连接 / 连接中");
 text("#diag-system",(sys.temperature==null?"温度未知":sys.temperature.toFixed(1)+" °C")+" · "+(sys.fan_rpm===undefined?"风扇转速未知":sys.fan_rpm+" RPM")+(sys.fan_state===undefined?"":" · 档位 "+sys.fan_state+"/"+sys.fan_max_state));
 }catch{text("#diag-board","无法读取诊断状态");}
}
$("#refresh-diagnostics").addEventListener("click",async()=>{await diagnostics();try{const r=await fetch("/api/settings");const d=await r.json();text("#diag-uart",d.uart_present?"设备存在（尚不代表板卡通信成功）":"串口设备不存在");}catch{}});
setInterval(()=>{if(!$("#admin-content").hidden)diagnostics();},5000);
setInterval(()=>{if(!$("#admin-content").hidden)loadMasters();},30000);
async function api(path,body){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-DMR-CSRF":csrf},body:JSON.stringify(body)});const data=await r.json();if(!r.ok)throw Error(data.error||"请求失败");return data}
async function loadSettings(){
 const form=$("#settings-form");$("#save-settings").disabled=true;text("#settings-error","");
 try{
  const response=await fetch("/api/settings");const data=await response.json();
  if(!response.ok||!data.ok)throw Error(data.error||"读取配置失败");
  text("#oled-status",data.oled_status?.message||"等待 OLED 服务状态");
  savedPassword(data.settings.hotspot_password_set);text("#diag-uart",data.uart_present?"设备存在（尚不代表板卡通信成功）":"串口设备不存在");
  for(const [name,value] of Object.entries(data.settings)){
   const field=form.elements.namedItem(name);if(!field||name==="hotspot_password")continue;
   if(field.type==="checkbox")field.checked=Boolean(value);
   else field.value=name.endsWith("_frequency")?(value/1000000).toFixed(6):value;
  }
  form.elements.namedItem("hotspot_password").value="";
  text("#settings-status",data.settings.hotspot_password_set?"本机配置已读取。热点密码留空时保持原值。":"首次配置：填写身份与频率，启用网络前填写热点密码。");
  await loadMasters();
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
  else if(["dmr_id","essid","color_code","uart_speed","master_port","oled_bus","oled_rotation","oled_brightness"].includes(field.name))data[field.name]=Number(field.value);
  else data[field.name]=field.value;
 }
 try{const result=await api("/api/settings",data);if(!result.ok)throw Error(result.error||"应用失败");text("#settings-status",result.dry_run?"模拟环境已验证并保存，未操作真实服务。":result.radio_restarted?"设置已保存，本机 DMR 服务已重新启动。":result.oled_restarted?"小屏设置已保存。":"设置已保存。");savedPassword(result.settings?.hotspot_password_set);form.elements.namedItem("hotspot_password").value="";setTimeout(refreshOledStatus,1000);}
 catch(error){text("#settings-error",error.message);text("#settings-status","设置未确认成功，请核对后重试。")}
 finally{$("#save-settings").disabled=false}
});

async function refreshOledStatus(){try{const r=await fetch("/api/settings");const data=await r.json();if(!r.ok)throw Error();text("#oled-status",data.oled_status?.message||"等待 OLED 服务状态");}catch{text("#oled-status","无法读取小屏状态，请确认管理登录状态。");}}
$("#refresh-oled").addEventListener("click",refreshOledStatus);

session();
