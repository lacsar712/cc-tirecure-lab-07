/* 轮胎硫化台 · 均匀性测（含复检影子票与升正） */
(function () {
  const api = "/api/unifys";
  const title = "均匀性测";
  async function refresh() {
    const rows = await TC.get(api);
    TC.renderTable(document.getElementById("data-table"), rows.items || [], ["id", "status", "note"]);
    const sum = await TC.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
    await refreshShadows();
    TC.loadReadiness("readiness-box");
  }
  async function refreshShadows() {
    const box = document.getElementById("shadow-box");
    if (!box) return;
    try {
      const out = await TC.get(api + "/shadows");
      const items = out.items || [];
      if (!items.length) { box.innerHTML = '<span class="muted">凭证旁路暂无影子票</span>'; return; }
      box.innerHTML = "<p class=\"muted\">凭证旁路影子票（只读归档，不计入正式台账）</p><ul>" +
        items.slice(0, 20).map(s =>
          `<li><span class="chip ${s.intent_state === "候审" ? "warn" : "ok"}">${s.intent_state}</span> ` +
          `${s.ticket_no} · ${s.batch_no} · ${s.track} · gram_mm=${s.gram_mm ?? ""}</li>`
        ).join("") + "</ul>";
    } catch (e) { box.textContent = e.message || String(e); }
  }
  function bind() {
    TC.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => TC.flash(e, true));
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await TC.post(api, body);
        TC.flash(title + "已写入", false);
        e.target.reset();
        await refresh();
      } catch (ex) { TC.flash(ex, true); }
    };
    const uniInput = document.getElementById("recheck-uni");
    const gramInput = document.getElementById("recheck-gram");
    document.getElementById("btn-recheck").onclick = async () => {
      try {
        const body = { uni_no: uniInput.value.trim() };
        if (gramInput.value.trim() !== "") body.gram_mm = gramInput.value.trim();
        const out = await TC.post(api + "/recheck", body);
        TC.flash("复检意图已进凭证旁路：" + out.intent.intent_no + "（双写两轨候审，正式台账零改）", false);
        await refresh();
      } catch (ex) { TC.flash(ex, true); }
    };
    document.getElementById("btn-promote").onclick = async () => {
      try {
        const out = await TC.post(api + "/promote", { uni_no: uniInput.value.trim() });
        TC.flash("升正完成：" + out.promoted.bal_no + "，挂靠边翻过关档", false);
        await refresh();
      } catch (ex) { TC.flash(ex, true); }
    };
    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await TC.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        TC.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { TC.flash(ex, true); }
    };
  }
  function start() {
    bind();
    setTimeout(async () => {
      try { await TC.boot(title); await refresh(); }
      catch (e) { TC.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
