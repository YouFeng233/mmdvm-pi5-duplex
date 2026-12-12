"use strict";
(() => {
  const el = id => document.getElementById(id);
  const {t, locale} = window.DMRi18n;
  const states = {standby:"已注册 · 待机", starting:"正在注册", offline:"未注册",
    arming:"准备回听", armed:"等待回听来电", "in-call":"回听中", stopped:"服务已停止",
    absent:"未安装线路服务", unknown:"状态未知"};
  let bridgeMode = "unknown";
  function lineLabel(state) {
    if (bridgeMode !== "off") {
      const label = {arming:"正在准备接听",armed:"等待来电","in-call":"电话处理中"}[state];
      if (label) return t(bridgeMode==="unknown" ? "状态未知" : label);
    }
    return t(states[state] || "状态未知");
  }
  function showBridge(bridge) {
    bridgeMode = bridge?.mode || "unknown";
    const trial = bridgeMode === "trial-v1";
    let title = "电话桥接状态未知", text = "等待线路和网关确认，请勿按 PTT 测试。";
    if (bridgeMode==="off") {
      title = "电话桥接与外呼已关闭";
      text = "线路待机时不会自动接听。手台暂时收不到来电提示，请勿按 PTT 测试电话联系人。";
    } else if (trial) {
      title = bridge.active ? "隔离测试 · 仅接听" : "隔离测试 · 待机";
      text = "公网语音已暂停。接听窗口结束后，仍需退出测试模式才能恢复公网语音。";
    } else if (["inbound-v1","presets-v1"].includes(bridgeMode)) {
      title = bridge.active ? (bridge.outbound ? "允许接听和预设外呼" : "仅允许接听") : "电话桥接与外呼已关闭";
      text = "仅限名单中的手台。更改名单或预设后，运行中的服务仍使用启动时的配置。";
    }
    el("bridge-title").textContent=t(title);
    el("bridge-note").textContent=t(text);
    el("trial-report").hidden=!trial;
    el("trial-left").textContent=trial && Number.isInteger(bridge.remaining) ?
      t("剩余时间")+" "+bridge.remaining+" s" : "";
    const list=el("trial-events");
    list.replaceChildren();
    if (!trial) return;
    const labels={"prompt-sent":"提示已发往 MMDVMHost",connected:"已接通并转为私呼",
      "alert-group":"PTT · 回复来电提示组",reply:"PTT · 电话私呼",
      "reply-collision":"同一时隙有多个回复，请等下一次提示后单台接听",
      "reply-timeout":"回复中断，请等下一次提示后重试",
      "reply-too-long":"按键时间过长，请短按并松开 PTT",
      "reply-invalid":"回复帧不完整或校验失败，请重新短按 PTT",
      "wrong-group":"回复到其他话组，已拦截",
      "outside-window":"未在接听窗口内，请等下一次提示",
      control:"PTT · 电话控制",preset:"预设外呼已拦截",
      "other-private":"其他私呼已拦截","other-group":"其他话组已拦截"};
    for (const row of bridge.events || []) {
      if (![1,2].includes(row.slot) || !Object.hasOwn(labels,row.event)) continue;
      const li=document.createElement("li");
      const slot=document.createElement("b");
      const timing=document.createElement("small");
      slot.textContent="TS"+row.slot;
      timing.textContent=Number.isInteger(row.delay) ? "+"+row.delay+" ms" : "";
      li.append(slot,document.createTextNode(t(labels[row.event])),timing);
      list.append(li);
    }
    el("trial-empty").hidden=!!list.childElementCount;
  }
  const entries = new Map();
  let csrf = "", saving = false, polling = false, revision = 0;
  const profiles = {
    abb:["AussieBB.nms1.voice.wide.net.au",5060,"udp","请填写 MyAussie 中的 VoIP 用户名和密码。"],
    crazytel:["",5060,"udp","填写 Crazytel Portal 为 SIP Trunk 分配的域名和中继凭据。"],
    telstra:["","","","使用 Telstra 为该线路提供的注册参数。家庭电话套餐可能不支持第三方设备。"],
    optus:["","","","使用 Optus 提供的注册参数。自备调制解调器的 nbn 套餐可能不含电话服务。"],
    voipline:["sipmreg.au.voipcloud.online",7060,"udp","请按 VoIPline 门户对应设备核对服务器和端口。"],
    voipms:["",5060,"udp","填写分配给来电号码的 VoIP.ms 节点域名。"],
    custom:["",5060,"udp","支持运营商或内网 PBX，请填写域名或 IPv4，端口单独填写。"]
  };
  let account = null, working = false;
  const form = el("line-form");
  const field = name => el("sip-"+name);
  function choose() {
    const values = profiles[el("provider").value];
    ["host","port","proto"].forEach((key,i) => field(key).value = values[i]);
    for (const key of ["user","secret","domain","auth","name"]) field(key).value="";
    el("provider-hint").textContent = t(values[3]);
  }
  function editLine(open) {
    form.hidden = !open;
    el("edit-line").setAttribute("aria-expanded",String(open));
    if (open) el("provider").focus();
    else {form.reset();choose();}
  }
  el("provider").addEventListener("change",choose);
  el("edit-line").addEventListener("click",()=>editLine(form.hidden));
  el("close-line").addEventListener("click",()=>editLine(false));
  el("transport-warning").hidden = window.isSecureContext;
  window.addEventListener("pagehide",()=>{field("secret").value="";});
  choose();
  let lineState = "", lastList = "";
  function summary(a) {
    if (a.id==="original") return t("原有线路");
    return [a.name,el("provider").querySelector('option[value="'+a.provider+'"]')?.textContent,
      a.server+":"+a.port,a.transport.toUpperCase(),"•••"+a.suffix].filter(Boolean).join(" / ");
  }
  function showAccount(value) {
    if (!value) return;
    account=value;
    const switching = value.state==="switching";
    const busy = switching || working;
    const key=JSON.stringify([value,lineState,bridgeMode,busy]);
    if (key===lastList) return;
    lastList=key;
    el("edit-line").disabled = busy || value.accounts.length>=value.limit;
    const list=el("active-line");
    list.replaceChildren();
    const add=(parent,tag,text)=>{
      const item=document.createElement(tag);
      item.textContent=text;
      parent.append(item);
      return item;
    };
    for (const item of [...(value.installed && value.has_original!==false?[{id:"original"}]:[]), ...value.accounts]) {
      const row=add(list,"div","");
      const selected=value.active===item.id;
      const title=add(row,"div","");
      const name=summary(item);
      add(title,"strong",name);
      const state = selected ? lineLabel(lineState) : t("未启用");
      add(title,"small",state);
      if(selected) row.classList.add("selected");
      const actions=add(row,"div","");
      actions.className="account-actions";
      function button(label,action){
        const b=add(actions,"button",t(label));
        b.type="button";
        b.dataset.action=action;
        b.disabled=busy || (action!=="delete" && (!value.installed ||
          !["standby","offline","stopped"].includes(lineState)));
        b.addEventListener("click",()=>change(action,item));
      }
      if (selected) {
        if(lineState==="offline" || lineState==="stopped") button("启用并注册","enable");
        button("停用","disable");
      } else {
        button(value.active && lineState!=="stopped" ? "切换并注册":"启用并注册","enable");
        if(item.id!=="original") button("删除","delete");
      }
    }
    el("account-result").textContent = t(!value.installed?"尚未安装线路切换组件，可先保存账号。":
      ({switching:"正在切换并确认注册，请稍候…",applied:"新线路注册成功。",disabled:"线路已停用，账号已保留。",
      deleted:"账号已删除。","not-registered":"未能注册，线路保持停用。",
      saved:"已加密保存，当前线路未切换。",restored:"注册未成功，已恢复原线路。",failed:"切换未完成，请检查线路状态。"})[value.state] || "");
  }
  async function change(action,item) {
    if (working || !csrf || !account) return;
    const msg={action,revision:account.revision};
    if (action==="save") {
      msg.name=field("name").value.trim();
      msg.profile={provider:el("provider").value, server:field("host").value.trim(),
        port:Number(field("port").value), transport:field("proto").value,
        username:field("user").value.trim(), password:field("secret").value,
        domain:field("domain").value.trim(), auth:field("auth").value.trim()};
      if (!window.isSecureContext && !confirm(t("当前是 HTTP 连接。确认在受信任的局域网上提交新账号？"))) return;
    }
    if(item) {
      const prompt = {enable:account.active && lineState!=="stopped" ?
        "这会断开原线路并尝试注册以下账号。注册失败将尝试恢复原线路，确认切换？":"启用此账号并开启开机自启？",
        disable:"停止注册并关闭开机自启？所有账号将保留。",delete:"删除此账号及其保存的密码？"};
      if(!confirm(t(prompt[action])+"\n"+summary(item))) return;
      msg.id=item.id;
    }
    el("account-error").textContent="";
    working=true;
    revision++;
    showAccount(account);
    for(const node of form.elements) node.disabled=true;
    try {
      const response=await fetch("/api/sip/account",{method:"POST",headers:{"Content-Type":"application/json",
        "X-DMR-CSRF":csrf},body:JSON.stringify(msg),signal:AbortSignal.timeout(15000)});
      if(response.status===401) return guest();
      const result=await response.json();
      if(!response.ok) {el("account-error").textContent=t(result.error);return;}
      account=result.account;
      editLine(false);
    } catch {el("account-error").textContent=t("未能保存，请刷新后检查。");}
    finally {
      field("secret").value="";
      working=false;
      for(const node of form.elements) node.disabled=false;
      showAccount(account);
    }
  }
  form.addEventListener("submit",event=>{event.preventDefault();change("save");});
  const radios=el("handset-form"), memberInputs=[el("handset-1"),el("handset-2")];
  const saveMembers=radios.querySelector("button[type=submit]");
  let savedMembers=null, edited=false, submitting=false, originalRevision=null;
  function fillMembers(info) {
    memberInputs.forEach((field,i)=>field.value=info?.members[i]??"");
    originalRevision=info?.revision;
    edited=false;
  }
  function memberReport(message,error=false) {
    el("member-result").textContent=t(message);
    el("member-result").classList.toggle("error",error);
  }
  function showMembers(info) {
    const modes={direct:"网关直连，电话流量未隔离",paired:"本地分流已配置，运行状态未验证",
      mismatch:"网关配置不一致，请检查",unconfigured:"请先配置电台"};
    if (["trial-v1","inbound-v1","presets-v1"].includes(bridgeMode))
      modes.paired="本地分流已配置，双端状态已核对";
    el("route-mode").textContent=t(modes[info?.route]||"状态未知");
    saveMembers.disabled=!info?.configured || info.error==="invalid" || submitting;
    if (!info) return;
    savedMembers=info;
    if (!edited && !submitting) fillMembers(info);
    const warnings=[];
    if (info.error==="invalid") warnings.push(t("名单文件无法读取。"));
    else if (info.error==="station") warnings.push(t("站点 ID 已更改，请核对名单并重新保存。"));
    else if (info.members.length===0) warnings.push(t("尚未指定手台。"));
    else if(info.shared) warnings.push(t("名单中有一台手台与站点共用 ID。"));
    if(info.blocked.length) warnings.push(t("以下手台不在电台白名单中")+" · "+info.blocked.join(", "));
    if(edited && info.revision!==originalRevision) {
      warnings.push(t("其他页面已更改配置，撤销修改后可重新载入。"));
      saveMembers.disabled=true;
    }
    el("member-status").textContent=warnings.join(" ");
  }
  radios.addEventListener("input",()=>{edited=true;memberReport("");});
  radios.addEventListener("reset",e=>{
    e.preventDefault();
    if (submitting) return;
    fillMembers(savedMembers);showMembers(savedMembers);memberReport("");
  });
  radios.addEventListener("submit",async e=>{
    e.preventDefault();
    if (submitting || !csrf || saveMembers.disabled || !originalRevision) return;
    const members=memberInputs.map(f=>f.value.trim()).filter(Boolean).map(Number);
    if (!members.length && savedMembers.members.length && !confirm(t("清空电话手台名单？"))) return;
    revision++;
    submitting=true;
    for (const f of radios.elements) f.disabled=true;
    memberReport("正在保存…");
    try {
      const response=await fetch("/api/sip/handsets",{method:"POST",headers:{"Content-Type":"application/json",
        "X-DMR-CSRF":csrf},body:JSON.stringify({members,revision:originalRevision}),signal:AbortSignal.timeout(8000)});
      if (response.status===401) return guest();
      const data=await response.json();
      if (!response.ok) return memberReport(data.error,true);
      if (!csrf) return;
      savedMembers=data.handsets;
      fillMembers(savedMembers);
      memberReport("名单已保存。");
    } catch {memberReport("未能保存，请刷新后检查。",true);}
    finally {
      submitting=false;
      for (const f of radios.elements) f.disabled=false;
      showMembers(savedMembers);
    }
  });
  function guest() {
    showBridge(null);
    savedMembers=null;
    fillMembers(null);
    memberReport("");
    el("member-status").textContent="";
    showMembers(null);
    editLine(false);
    csrf = "";
    el("sip-content").hidden = true;
    el("admin-login").hidden = false;
    el("last").textContent = t("请先登录");
    for (const row of entries.values()) {
      row.input.value = "";
      row.label.textContent = "—";
    }
    DMRSession.sync(false);
  }
  function report(message, error=false) {
    el("feedback").textContent = t(message);
    el("feedback").classList.toggle("error", error);
  }
  function renderBook(book) {
    for (const [id, row] of entries) {
      row.label.textContent = book[id] ? "•••• " + book[id] : t("未设置");
      row.remove.disabled = !book[id];
    }
  }
  async function save(id, number) {
    if (saving || !csrf) return;
    if (number === null && !window.confirm(t("清除此预设号码？"))) return;
    saving = true;
    revision++;
    const row = entries.get(id);
    row.input.disabled = true;
    report("正在保存…");
    try {
      const r = await fetch("/api/sip/preset", {method:"POST", headers:{"Content-Type":"application/json",
        "X-DMR-CSRF":csrf}, body: JSON.stringify({id, number}), signal:AbortSignal.timeout(8000)});
      if (r.status === 401) return guest();
      const data = await r.json();
      if (!r.ok) return report(data.error || "未能保存，请刷新后检查。",true);
      row.input.value = "";
      renderBook(data.presets);
      report(number === null ? "预设已清除" : "已保存到本机，未拨号。");
    } catch { report("未能保存，请刷新后检查。",true); }
    finally { row.input.disabled = false; saving = false; }
  }
  function initPlan(plan) {
    if (!plan || entries.size) return;
    const english=locale.startsWith("en");
    const append=(parent,tag,value)=>{
      const node=document.createElement(tag);
      node.textContent=value;
      parent.append(node);
      return node;
    };
    const all=el("number-list");
    const showRow=(node,r)=>{
      const id=append(node,"b",String(r.first));
      if (r.first!==r.last) append(id,"small","– "+r.last);
      const title=append(node,"span",r.name || "—");
      append(title,"small",r.kind==="TG" ? t("组呼") : r.kind==="PC" ? t("私呼") : "—");
      append(node,"span",english?r.en:r.zh);
    };
    el("plan-range").textContent=plan.first+" – "+plan.last+"  ·  v"+plan.version;
    for(const row of plan.rows) showRow(all,row);
    for(const row of plan.rows.filter(r=>r.key).sort((a,b)=>b.first-a.first)) showRow(el("key-list"),row);
    for(const row of plan.rows.filter(r=>r.preset).sort((a,b)=>a.preset-b.preset)) {
      const id=String(row.first), name=row.name;
      const form = document.createElement("form");
      const title = document.createElement("label");
      const code = document.createElement("small");
      const label = document.createElement("output");
      const input = document.createElement("input");
      const submit = document.createElement("button");
      const remove = document.createElement("button");
      title.htmlFor = input.id = "preset-" + id;
      code.textContent = id;
      title.append(name, code);
      input.type = "tel";
      input.placeholder = "04xx xxx xxx";
      input.required = true;
      input.autocomplete = "off";
      input.maxLength = 18;
      submit.type = "submit";
      submit.textContent = t("保存");
      remove.type = "button";
      remove.disabled = true;
      remove.textContent = t("清除");
      remove.setAttribute("aria-label", t("清除") + " " + name);
      form.append(title, label, input, submit, remove);
      form.addEventListener("submit", event => {
        event.preventDefault();
        save(id, input.value.replace(/ /g, ""));
      });
      remove.addEventListener("click", () => save(id, null));
      el(row.preset<=2 ? "presets" : "extra-presets").append(form);
      entries.set(id, {input, label, remove});
    }
  }
  function render(data, state) {
    const line = data?.line;
    el("line").textContent = lineLabel(line?.state);
    el("line").classList.toggle("online", ["standby","armed","arming","in-call"].includes(line?.state) && !(bridgeMode==="unknown" && line.state!=="standby"));
    el("uptime").textContent = line?.uptime == null ? "—" :
      Math.floor(line.uptime/3600) + " h " + Math.floor(line.uptime%3600/60) + " min";
    el("renewals").textContent = line?.renewals ?? "—";
    el("boot").textContent = line?.autostart == null ? "—" : t(line.autostart ? "已开启" : "已关闭");
    for (const n of [1,2]) {
      const call = state?.slots?.[n];
      const available = state?.broker && state?.services?.host === "active" && state?.modem?.open;
      const active = available && call?.status === "active";
      el("slot"+n).textContent = !data?.enabled[n-1] && data ? t("已关闭") :
        !available ? "—" : !active ? t("空闲") : call.group ? "TG "+call.target : t("私呼");
      el("mode"+n).textContent = active ? t(call.source === "rf" ? "本地接收" : "网络下行") : "";
    }
  }
  async function read(path) {
    const r = await fetch(path,{cache:"no-store", signal:AbortSignal.timeout(6000)});
    if (r.status === 401) { guest(); return null; }
    if (!r.ok) throw Error();
    return r.json();
  }
  async function poll() {
    if (document.hidden || polling) return;
    polling = true;
    const current = revision;
    try {
      if (!csrf) {
        const session = await read("/api/session");
        if (!session?.authenticated) return guest();
        if (!DMRSession.sync(true)) return;
        csrf = session.csrf;
      }
      const [data,state] = await Promise.all([read("/api/sip"), read("/api/state").catch(()=>null)]);
      if (!data || !csrf) return;
      showBridge(data.bridge);
      initPlan(data.number_plan);
      if (current===revision) showMembers(data.handsets);
      if (!saving && current === revision) renderBook(data.presets);
      if (!working && current === revision) {lineState=data.line?.state;showAccount(data.account);}
      render(data,state);
      el("sip-content").hidden = false;
      el("last").classList.remove("error");
      el("last").textContent = t("更新于") + " " + new Date().toLocaleTimeString(locale,{hour12:false});
    } catch {
      showBridge(null);
      render(null,null);
      showMembers(null);
      el("last").classList.add("error");
      el("last").textContent = t("状态读取失败，正在重试…");
    } finally { polling = false; }
  }
  document.addEventListener("visibilitychange",poll);
  poll();
  setInterval(()=>{if(bridgeMode==="trial-v1") poll();},1000);
  setInterval(()=>{if(bridgeMode!=="trial-v1") poll();},5000);
})();
