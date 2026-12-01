/* 谛听手机端：配对 + 操作队列（离线可用，op_id 幂等重放）+ 按 etag 拉取快照。 */
(() => {
  "use strict";

  const LS = { token: "diting.token", device: "diting.device", queue: "diting.queue",
               snap: "diting.snapshot", synced: "diting.syncedAt", screens: "diting.screens" };
  const POLL_MS = 15000;
  const DIMS = [
    ["risk_aversion", "风险规避", "敢于尝试", "保守谨慎"],
    ["price_sensitivity", "价格敏感", "不太在意价格", "非常看重性价比"],
    ["brand_orientation", "品牌导向", "看产品本身", "认准大品牌"],
    ["evidence_appetite", "证据偏好", "给我结论就好", "要看完整证据"],
  ];
  const INTEREST_LABEL = { home_appliance: "家电", skincare: "护肤美妆", health_food: "保健食品",
                           finance: "理财金融", digital: "数码" };
  const LEVEL_LABEL = { high: "高风险", medium: "中风险", low: "低风险" };
  const SOURCE_LABEL = { manual: "手动登记", bilibili: "B站", xiaohongshu: "小红书", douyin: "抖音", weibo: "微博" };

  const $ = (id) => document.getElementById(id);
  const load = (k, d) => { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } };
  const save = (k, v) => localStorage.setItem(k, JSON.stringify(v));
  const uuid = () => (crypto.randomUUID ? crypto.randomUUID()
    : "op-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 12));

  let snapshot = load(LS.snap, null);
  let flushing = false;
  let pollTimer = null;

  function el(tag, attrs = {}, ...children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") node.className = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else if (v !== undefined && v !== null) node.setAttribute(k, v);
    }
    for (const c of children.flat()) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return node;
  }

  function toast(msg) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(() => t.classList.remove("show"), 2600);
  }

  // ── 网络 ─────────────────────────────────────────────────────
  const token = () => localStorage.getItem(LS.token) || "";

  async function api(path, { method = "GET", body, headers = {} } = {}) {
    const h = { Accept: "application/json", ...headers };
    if (token()) h.Authorization = "Bearer " + token();
    if (body !== undefined) h["Content-Type"] = "application/json";
    const res = await fetch(path, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body),
                                    cache: "no-store" });
    if (res.status === 401 && token()) { forgetDevice("本设备已被电脑端吊销，请重新配对"); throw new Error("unauthorized"); }
    return res;
  }

  function setSync(state, text) {
    $("sync-dot").className = "dot " + state;
    $("sync-text").textContent = text;
  }

  function refreshSyncBadge(errText) {
    const q = load(LS.queue, []);
    $("set-queue").textContent = String(q.length);
    if (!token()) return setSync("", "未连接");
    if (errText) return setSync("err", errText);
    if (q.length) return setSync("pending", `${q.length} 项待同步`);
    setSync("ok", "已同步");
  }

  // ── 操作队列 ─────────────────────────────────────────────────
  function enqueue(kind, payload) {
    const op = { op_id: uuid(), kind, payload, ts: Date.now() / 1000 };
    const q = load(LS.queue, []);
    q.push(op);
    save(LS.queue, q);
    refreshSyncBadge();
    renderAll();
    flush();
    return op.op_id;
  }

  async function flush() {
    if (flushing || !token()) return;
    const q = load(LS.queue, []);
    if (!q.length) return pullSnapshot();
    flushing = true;
    try {
      const res = await api("/api/ops", { method: "POST", body: { ops: q.slice(0, 100) } });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      const done = new Set();
      for (const r of data.results) {
        if (r.ok || !(r.error && r.error.retryable)) done.add(r.op_id);
        if (!r.ok && !(r.error && r.error.retryable) && r.kind !== "share.screen") {
          toast((r.error && r.error.message) || "操作未生效");
        }
        if (r.kind === "share.screen") recordScreen(r);
      }
      save(LS.queue, load(LS.queue, []).filter((op) => !done.has(op.op_id)));
      refreshSyncBadge();
      if (!snapshot || data.etag !== snapshot.etag) await pullSnapshot(true);
      if (data.results.some((r) => !r.ok && r.error && r.error.retryable)) refreshSyncBadge("部分操作稍后重试");
    } catch (e) {
      if (e.message !== "unauthorized") refreshSyncBadge("离线，已暂存");
    } finally {
      flushing = false;
    }
    if (load(LS.queue, []).length && navigator.onLine && !flush._retry) {
      flush._retry = setTimeout(() => { flush._retry = null; flush(); }, 10000);
    }
  }

  async function pullSnapshot(force = false) {
    if (!token()) return;
    try {
      const headers = (!force && snapshot) ? { "If-None-Match": snapshot.etag } : {};
      const res = await api("/api/snapshot", { headers });
      if (res.status === 304) { save(LS.synced, Date.now()); refreshSyncBadge(); renderSettings(); return; }
      if (!res.ok) throw new Error("HTTP " + res.status);
      snapshot = await res.json();
      save(LS.snap, snapshot);
      save(LS.synced, Date.now());
      refreshSyncBadge();
      renderAll();
    } catch (e) {
      if (e.message !== "unauthorized") refreshSyncBadge("离线");
    }
  }

  function startPolling() {
    stopPolling();
    if (document.visibilityState === "visible" && token()) pollTimer = setInterval(flush, POLL_MS);
  }
  function stopPolling() { if (pollTimer) clearInterval(pollTimer); pollTimer = null; }

  // ── 配对 ─────────────────────────────────────────────────────
  async function pair(code, name) {
    $("pair-error").textContent = "";
    try {
      const res = await fetch("/api/pair", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify({ code, device_name: name }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) { $("pair-error").textContent = data.detail || "配对失败"; return; }
      localStorage.setItem(LS.token, data.token);
      save(LS.device, { device_id: data.device_id, name: data.device_name });
      toast("配对成功");
      afterPaired();
    } catch {
      $("pair-error").textContent = "无法连接电脑，请确认手机与电脑在同一局域网";
    }
  }

  function forgetDevice(msg) {
    for (const k of Object.values(LS)) localStorage.removeItem(k);
    snapshot = null;
    stopPolling();
    if (msg) toast(msg);
    route();
  }

  function afterPaired() {
    const pendingShare = sessionStorage.getItem("diting.share");
    location.hash = pendingShare ? "#screen" : "#profile";
    flush();
    startPolling();
  }

  // ── 渲染 ─────────────────────────────────────────────────────
  const pendingOf = (kinds) => load(LS.queue, []).filter((op) => kinds.includes(op.kind));

  function renderEntries(target) {
    const list = $(target + "-list");
    const data = snapshot && snapshot[target];
    list.replaceChildren();
    $(target + "-usage").textContent = data ? `${data.char_count}/${data.char_limit} 字` : "";
    const entries = data ? data.entries : [];
    const pending = pendingOf(["memory.add", "memory.remove", "memory.replace"]).filter((op) => op.payload.target === target);
    const removing = new Set(pending.filter((op) => op.kind !== "memory.add").map((op) => op.payload.old_text));
    entries.forEach((text) => {
      if (removing.has(text)) return;
      list.append(entryItem(target, text));
    });
    pending.filter((op) => op.kind !== "memory.remove" && op.payload.content).forEach((op) => {
      list.append(el("li", { class: "pending" }, el("span", { class: "text" }, op.payload.content + "（待同步）")));
    });
    if (!list.children.length) list.append(el("li", { class: "empty" }, snapshot ? "暂无条目" : "等待首次同步…"));
  }

  function entryItem(target, text) {
    const li = el("li");
    const view = () => li.replaceChildren(
      el("span", { class: "text" }, text),
      el("span", { class: "actions" },
        el("button", { class: "btn small", type: "button", "aria-label": "编辑条目：" + text.slice(0, 20),
                       onclick: edit }, "编辑"),
        el("button", { class: "btn small danger", type: "button", "aria-label": "删除条目：" + text.slice(0, 20),
                       onclick: () => { if (confirm("删除这条？\n" + text)) enqueue("memory.remove", { target, old_text: text }); } },
           "删除")));
    function edit() {
      const ta = el("textarea", { rows: "3", "aria-label": "编辑条目内容" });
      ta.value = text;
      li.replaceChildren(ta, el("span", { class: "actions" },
        el("button", { class: "btn small primary", type: "button", "aria-label": "保存修改",
                       onclick: () => { const v = ta.value.trim(); if (v && v !== text) enqueue("memory.replace", { target, old_text: text, content: v }); else view(); } },
           "保存"),
        el("button", { class: "btn small", type: "button", "aria-label": "取消编辑", onclick: view }, "取消")));
      ta.focus();
    }
    view();
    return li;
  }

  function renderDims() {
    const box = $("dims");
    box.replaceChildren();
    const state = (snapshot && snapshot.profile && snapshot.profile.state) || {};
    const conf = (snapshot && snapshot.profile && snapshot.profile.confidence) || {};
    const pending = {};
    pendingOf(["profile.set"]).forEach((op) => { pending[op.payload.key] = op.payload.value; });
    for (const [key, label, lo, hi] of DIMS) {
      const value = pending[key] ?? state[key] ?? 0.5;
      const id = "dim-" + key;
      const out = el("span", { class: "val" }, describeConf(value, conf[key], key in pending));
      const input = el("input", { id, type: "range", min: "0", max: "100", step: "5", value: String(Math.round(value * 100)),
                                  "aria-label": label, "aria-valuetext": `${label} ${Math.round(value * 100)}%` });
      input.addEventListener("input", () => {
        out.textContent = `${input.value}%`;
        input.setAttribute("aria-valuetext", `${label} ${input.value}%`);
      });
      input.addEventListener("change", () => enqueue("profile.set", { key, value: Number(input.value) / 100 }));
      box.append(el("div", { class: "dim" },
        el("div", { class: "dim-head" }, el("label", { for: id }, label), out),
        input, el("div", { class: "ends", "aria-hidden": "true" }, el("span", {}, lo), el("span", {}, hi))));
    }
  }

  function describeConf(v, c, pending) {
    const pct = Math.round(v * 100) + "%";
    if (pending) return pct + " · 待同步";
    if (c >= 1) return pct + " · 本人设定";
    if (c > 0) return pct + " · 行为推断";
    return pct + " · 默认";
  }

  function renderInterests() {
    const list = $("interest-list");
    list.replaceChildren();
    const items = Object.entries((snapshot && snapshot.interests) || {}).sort((a, b) => b[1] - a[1]);
    if (!items.length) { list.append(el("li", {}, el("span", { class: "muted" }, "暂无（甄别与浏览授权会逐步积累）"))); return; }
    for (const [k, v] of items.slice(0, 8)) {
      const bar = el("span");
      bar.style.width = Math.round(v * 100) + "%";
      list.append(el("li", {}, el("span", {}, INTEREST_LABEL[k] || k),
        el("span", { class: "bar", role: "img", "aria-label": `${INTEREST_LABEL[k] || k} ${Math.round(v * 100)}%` }, bar),
        el("span", { class: "num" }, Math.round(v * 100) + "%")));
    }
  }

  function renderFollows() {
    const list = $("follow-list");
    list.replaceChildren();
    const supported = !snapshot || !snapshot.features || snapshot.features.ip_follow;
    $("follow-unsupported").hidden = supported;
    const follows = (snapshot && snapshot.follows) || [];
    const pending = pendingOf(["ip.follow"]).map((op) => op.payload);
    for (const f of follows) {
      list.append(el("li", {}, el("span", { class: "text" },
        `${f.name}（${f.kind_label || (f.kind === "ip" ? "IP" : "明星")} · ${f.source_label || SOURCE_LABEL[f.source] || f.source}）`)));
    }
    for (const f of pending) {
      list.append(el("li", { class: "pending" }, el("span", { class: "text" }, `${f.name}（待同步）`)));
    }
    if (!list.children.length) list.append(el("li", { class: "empty" }, "还没有关注"));
  }

  function recordScreen(r) {
    const list = load(LS.screens, []).filter((x) => x.op_id !== r.op_id);
    list.unshift({ op_id: r.op_id, ok: r.ok, result: r.result, error: r.error, at: Date.now() });
    save(LS.screens, list.slice(0, 10));
    renderScreens();
  }

  function renderScreens() {
    const box = $("screen-results");
    box.replaceChildren();
    for (const op of pendingOf(["share.screen"])) {
      box.append(el("div", { class: "card result" }, el("p", { class: "level" }, "等待甄别"),
        el("p", { class: "src" }, (op.payload.text || op.payload.url || "").slice(0, 120)),
        el("p", { class: "hint" }, "联网后自动提交到电脑甄别")));
    }
    for (const s of load(LS.screens, [])) {
      if (!s.ok) {
        box.append(el("div", { class: "card result" }, el("p", { class: "level level-high" }, "甄别失败"),
          el("p", {}, (s.error && s.error.message) || "")));
        continue;
      }
      const r = s.result;
      const reasons = r.reasons && r.reasons.length ? r.reasons : ["未发现明显风险信号"];
      box.append(el("div", { class: "card result " + r.level },
        el("p", { class: "level level-" + r.level }, `${LEVEL_LABEL[r.level] || r.level}（风险分 ${Number(r.score).toFixed(2)}）`),
        r.url ? el("p", { class: "src" }, r.url) : "",
        el("h2", {}, "主要理由"),
        el("ul", {}, reasons.map((x) => el("li", {}, x))),
        el("details", {}, el("summary", {}, "完整报告"), el("pre", { class: "rendered" }, r.rendered || ""))));
    }
  }

  function renderSettings() {
    const dev = load(LS.device, null);
    $("set-device").textContent = dev ? `${dev.name}（${dev.device_id}）` : "—";
    $("set-revision").textContent = snapshot ? String(snapshot.revision) : "—";
    const at = load(LS.synced, 0);
    $("set-synced").textContent = at ? new Date(at).toLocaleString("zh-CN") : "—";
    $("set-queue").textContent = String(load(LS.queue, []).length);
  }

  function renderAll() {
    renderEntries("user");
    renderEntries("memory");
    renderDims();
    renderInterests();
    renderFollows();
    renderScreens();
    renderSettings();
  }

  // ── 路由 ─────────────────────────────────────────────────────
  const VIEWS = ["pair", "profile", "memory", "screen", "follow", "settings"];

  function route() {
    const hash = location.hash.slice(1);
    if (hash.startsWith("pair=")) {
      const code = hash.slice(5).replace(/\D/g, "").slice(0, 6);
      $("pair-code").value = code;
      history.replaceState(null, "", "#pair");
    }
    if (hash.startsWith("share?")) {
      const p = new URLSearchParams(hash.slice(6));
      sessionStorage.setItem("diting.share", JSON.stringify({ title: p.get("title") || "", text: p.get("text") || "", url: p.get("url") || "" }));
      history.replaceState(null, "", "#screen");
    }
    let view = (location.hash.slice(1) || "profile").split(/[=?]/)[0];
    if (!token()) view = "pair";
    else if (!VIEWS.includes(view) || view === "pair") view = "profile";
    for (const v of VIEWS) $("view-" + v).hidden = v !== view;
    $("tabbar").hidden = !token();
    document.querySelectorAll(".tabbar a").forEach((a) => {
      if (a.dataset.tab === view) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    if (view === "screen") consumeShare();
    if (view === "pair") $("pair-code").focus();
  }

  function consumeShare() {
    const raw = sessionStorage.getItem("diting.share");
    if (!raw || !token()) return;
    sessionStorage.removeItem("diting.share");
    const s = JSON.parse(raw);
    if (s.text || s.url || s.title) {
      enqueue("share.screen", s);
      toast("已提交甄别");
    }
  }

  // ── 事件 ─────────────────────────────────────────────────────
  function bind() {
    window.addEventListener("hashchange", route);
    $("pair-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const code = $("pair-code").value.trim();
      if (!/^\d{6}$/.test(code)) { $("pair-error").textContent = "请输入 6 位数字配对码"; return; }
      pair(code, $("pair-name").value.trim() || guessDeviceName());
    });
    document.querySelectorAll(".add-form").forEach((form) => form.addEventListener("submit", (e) => {
      e.preventDefault();
      const ta = form.querySelector("textarea");
      const content = ta.value.trim();
      if (!content) return;
      enqueue("memory.add", { target: form.dataset.target, content });
      ta.value = "";
    }));
    $("screen-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const text = $("screen-text").value.trim();
      if (!text) return;
      const url = (text.match(/https?:\/\/\S+/) || [""])[0];
      enqueue("share.screen", url && url === text ? { url } : { text, url });
      $("screen-text").value = "";
      toast(navigator.onLine ? "正在甄别…" : "已暂存，联网后自动甄别");
    });
    $("follow-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const name = $("follow-name").value.trim();
      if (!name) return;
      const kind = (document.querySelector("input[name=kind]:checked") || {}).value || "star";
      enqueue("ip.follow", { name, kind, source: $("follow-source").value });
      $("follow-name").value = "";
    });
    $("sync-btn").addEventListener("click", () => token() && flush());
    $("sync-now").addEventListener("click", () => flush());
    $("unpair").addEventListener("click", async () => {
      if (!confirm("确定解除配对？")) return;
      try { await api("/api/unpair", { method: "POST" }); } catch { /* 离线也要清本机 */ }
      forgetDevice("已解除配对");
    });
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") { flush(); startPolling(); } else stopPolling();
    });
    window.addEventListener("online", () => flush());
    window.addEventListener("offline", () => refreshSyncBadge("离线，已暂存"));
  }

  function guessDeviceName() {
    const ua = navigator.userAgent;
    if (/iPhone/.test(ua)) return "iPhone";
    if (/iPad/.test(ua)) return "iPad";
    const m = ua.match(/Android[^;]*;\s*([^;)]+)/);
    return m ? m[1].trim().slice(0, 40) : "手机";
  }

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
  }
  bind();
  renderAll();
  route();
  refreshSyncBadge();
  if (token()) { flush(); startPolling(); }
})();
