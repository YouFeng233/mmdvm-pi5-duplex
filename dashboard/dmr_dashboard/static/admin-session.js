"use strict";
// The server is the only source of the menu. A storage event carries no credentials.
const DMRSession = (() => {
  const wizard = /^\/setup\/?$/.test(location.pathname);
  let menu = document.getElementById("admin-nav");
  let showGuestStatus;
  const signal = "dmr.session.changed";
  let reloading = false;

  function sync(authenticated) {
    if (reloading) return false;
    if (wizard || Boolean(menu) === authenticated) return true;
    if (menu) {
      menu.remove();
      menu = null;
      document.querySelector("main").classList.add("admin-guest");
      // A maintenance page can keep its progress message and sign-in link.
      if (showGuestStatus?.()) return true;
    }
    reloading = true;
    document.querySelector("main").hidden = true;
    location.reload();
    return false;
  }

  function notify() {
    try { localStorage.setItem(signal, String(Date.now())); } catch {}
  }

  async function recheck() {
    if (wizard || reloading) return;
    try {
      const response = await fetch("/api/session", {cache: "no-store"});
      if (response.ok) sync((await response.json()).authenticated === true);
    } catch { /* A transient network failure is not a logout. */ }
  }

  window.addEventListener("storage", event => {
    if (event.key === signal) recheck();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) recheck();
  });
  window.addEventListener("pagehide", event => {
    if (event.persisted && menu) menu.hidden = true;
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload();
  });
  return Object.freeze({sync, notify, recheck, onLogout(handler) { showGuestStatus = handler; }});
})();
