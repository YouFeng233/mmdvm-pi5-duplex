"use strict";
(() => {
  const form = document.querySelector("#remote-form");
  const token = document.querySelector("#remote-token");
  const button = form.querySelector("button");
  const status = document.querySelector("#remote-status");
  const login = document.querySelector("#remote-login");
  let csrf = "";

  function showConnector(info) {
    form.hidden = !info.installed;
    if (!info.installed) status.textContent = "此镜像未安装 Cloudflare 连接器。";
    else if (!info.configured) status.textContent = "等待绑定 Tunnel。";
    else if (info.state === "active") status.textContent = "连接器在运行。请在 Cloudflare 检查 Tunnel 是否在线，并打开域名验证。";
    else if (info.state === "failed") status.textContent = "连接器启动失败，请检查令牌后重试。";
    else status.textContent = "已保存 Tunnel 令牌，连接器尚未就绪。";
  }

  async function initialize() {
    try {
      const response = await fetch("/api/session", {cache: "no-store"});
      if (!response.ok) throw Error();
      const session = await response.json();
      if (!DMRSession.sync(session.authenticated === true)) return;
      if (!session.authenticated) {
        login.hidden = false;
        status.textContent = "请先登录面板。";
        return;
      }
      csrf = session.csrf;
      const connector = await fetch("/api/remote", {cache: "no-store"});
      if (!connector.ok) throw Error();
      showConnector(await connector.json());
    } catch {
      status.textContent = "暂时无法读取连接器状态。";
    }
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    button.disabled = true;
    status.textContent = "正在启动连接器…";
    const body = JSON.stringify({token: token.value.trim()});
    token.value = "";
    try {
      const response = await fetch("/api/remote/cloudflare", {
        method: "POST", headers: {"Content-Type": "application/json", "X-DMR-CSRF": csrf}, body
      });
      const result = await response.json();
      if (response.ok) showConnector(result);
      else status.textContent = result.error || "连接器配置未保存。";
    } catch {
      status.textContent = "连接中断，请刷新页面检查服务状态。";
    } finally {
      button.disabled = false;
    }
  });
  window.addEventListener("pagehide", () => {token.value = "";});
  initialize();
})();
