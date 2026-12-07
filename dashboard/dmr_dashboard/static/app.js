"use strict";
let latest, filter="all", readinessReported=false;
const $=s=>document.querySelector(s);
const text=(s,v)=>{const el=$(s);if(el)el.textContent=v};
const metric=(v,suffix)=>v===null||v===undefined?"—":Number(v).toFixed(1)+suffix;
const fmtTime=t=>new Date(t*1000).toLocaleTimeString("zh-CN",{hour12:false,timeZone:latest?.system?.timezone||"UTC"});
function render(state){
 latest=state; $("#demo").hidden=!state.demo;
 const networks=Object.entries(state.networks||{}), connected=state.broker&&networks.some(([,n])=>n.state==="connected");
 text("#network",connected?"BrandMeister 已连接":networks.some(([,n])=>n.reason==="auth")?"BrandMeister 认证失败":state.broker?"BrandMeister 未连接":"采集器未连接");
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
 text("#modem","双工板 · "+(state.broker&&state.services?.host==="active"&&state.modem?.open?"通信正常 · "+state.modem.description:state.modem?.problem?"初始化失败 · "+state.modem.problem:"等待初始化"));
 const sys=state.system||{};
 text("#system",[sys.architecture,sys.kernel,sys.timezone,sys.ntp_synchronized===true?"NTP 已同步":sys.ntp_synchronized===false?"NTP 未同步":"校时状态未知",sys.temperature===null||sys.temperature===undefined?null:sys.temperature.toFixed(0)+"°C", sys.fan_rpm===undefined?null:"风扇 "+sys.fan_rpm+" RPM", "DMR Desk "+(sys.dashboard_version||"")].filter(Boolean).join(" · "));
 text("#admin-version","面板版本："+(sys.dashboard_version||"未知"));
}
async function poll(){try{const r=await fetch("/api/state",{cache:"no-store"});if(!r.ok)throw Error();render(await r.json());$("#connection").hidden=true;if(!readinessReported){document.documentElement.dataset.dmrReady="1";readinessReported=true;}}catch{$("#connection").hidden=false;text("#network","面板离线");$("#network").classList.remove("online");for(const slot of [1,2]){$("#slot"+slot).classList.remove("active");text("#slot"+slot+" .state","数据过期");}}finally{setTimeout(poll,1000)}}
document.querySelectorAll("[data-filter]").forEach(button=>button.addEventListener("click",()=>{filter=button.dataset.filter;document.querySelectorAll("[data-filter]").forEach(b=>b.classList.toggle("selected",b===button));if(latest)render(latest)}));
async function firstOpen(){try{const r=await fetch("/api/session");const info=await r.json();if(info.setup_required&&info.lan_setup_enabled)location.replace("/setup");}catch{}}
firstOpen();poll();
