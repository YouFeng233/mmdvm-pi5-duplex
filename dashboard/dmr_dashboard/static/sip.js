"use strict";
(() => {
  const el = id => document.getElementById(id);
  const {t, locale} = window.DMRi18n;
  const states = {standby:"已注册 · 待机", starting:"正在注册", offline:"未注册",
    arming:"准备回听", armed:"等待回听来电", "in-call":"回听中", stopped:"服务已停止",
    absent:"未安装线路服务", unknown:"状态未知"};
  const entries = new Map();
  let csrf = "", saving = false, polling = false, revision = 0;
  function guest() {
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
  for (const [id, name] of [["16000001","SIP Phone"],["16000004","SIP Mobile 2"]]) {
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
    el("presets").append(form);
    entries.set(id, {input, label, remove});
  }
  function render(data, state) {
    const line = data?.line;
    el("line").textContent = t(states[line?.state] || "状态未知");
    el("line").classList.toggle("online", ["standby","armed","arming","in-call"].includes(line?.state));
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
      if (!saving && current === revision) renderBook(data.presets);
      render(data,state);
      el("sip-content").hidden = false;
      el("last").classList.remove("error");
      el("last").textContent = t("更新于") + " " + new Date().toLocaleTimeString(locale,{hour12:false});
    } catch {
      render(null,null);
      el("last").classList.add("error");
      el("last").textContent = t("状态读取失败，正在重试…");
    } finally { polling = false; }
  }
  document.addEventListener("visibilitychange",poll);
  poll();
  setInterval(poll,5000);
})();
