// "Let your AI help": the reader's own AI reads this page and points at things on it. Nothing happens before the button is pressed: until then no
// line is open and no pairing exists. The line goes to this website's own server only. The AI can point, scroll, press what is on this website and
// write in the box. It cannot leave the site, type for the reader, or run code. Stop, or closing the page, ends it; an hour ends it too.
(() => {
  const th = document.documentElement.lang === "th", t = (en, thai) => (th ? thai : en);
  const OK = /^(relic5\.buildwithoracle\.com|localhost|127\.0\.0\.1)$/;                  // elsewhere there is no server behind the page
  if (!OK.test(location.hostname) || !window.WebSocket || !crypto.randomUUID) return;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const store = { get: () => { try { return JSON.parse(sessionStorage.getItem("helper")); } catch { return null; } }, set: (v) => { try { v ? sessionStorage.setItem("helper", JSON.stringify(v)) : sessionStorage.removeItem("helper"); } catch {} } };
  let me = null, ws = null, state = "off", beat = 0, tries = 0, leaving = false, ears = [];

  // ---- what the reader sees
  const bubble = el("button", { className: "help-open", type: "button" }), log = el("div", { className: "help-log" }), box = el("section", { className: "help-box", hidden: true });
  const dialog = el("dialog", { className: "help-win" }), cursor = el("div", { className: "help-cursor", hidden: true, ariaHidden: "true" });
  const line = el("p", { className: "help-line" }), input = el("input", { maxLength: 500, autocomplete: "off", placeholder: t("Write to your AI…", "พิมพ์ถึง AI…"), ariaLabel: t("Write to your AI", "พิมพ์ถึง AI") });
  box.ariaLabel = t("Your AI on this page", "AI ของคุณบนหน้านี้"); log.setAttribute("aria-live", "polite");
  const brief = () => th
    ? `ช่วยพาฉันดูหน้าเว็บ relic5 ที่ฉันเปิดอยู่\nหน้า: ${location.origin}${location.pathname}\nรหัสจับคู่: ${me.id}\nMCP: ${location.origin}/mcp\nเริ่มจากเรียก tool read_skill แล้วทำตามนั้น\nถ้าไม่มี MCP client: curl -s ${location.origin}/mcp -H 'content-type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"read_skill"}}'`
    : `Please help me with the relic5 web page I have open.\nPage: ${location.origin}${location.pathname}\nPairing: ${me.id}\nMCP: ${location.origin}/mcp\nStart with the tool read_skill and do what it says.\nNo MCP client? curl -s ${location.origin}/mcp -H 'content-type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"read_skill"}}'`;
  const TABS = {
    ai: [t("Send to AI", "ส่งให้ AI"), t("Copy this and paste it to your AI (Claude, Codex, …). It reads how to do it and comes to this page.", "คัดลอกข้อความนี้ วางให้ AI ของคุณ (Claude, Codex, …) มันจะอ่านวิธีใช้เอง แล้วต่อเข้ามาที่หน้านี้"), brief,
      t("Only an AI with this pairing gets in. Do not give it to anybody else.", "เฉพาะ AI ที่มีรหัสนี้เข้ามาได้ อย่าส่งให้คนอื่น")],
    mcp: [t("Add the MCP", "ติดตั้ง MCP เอง"), t("Add it once, and your AI knows this website.", "ติดตั้งครั้งเดียว AI ของคุณจะรู้จักเว็บนี้"), () => `claude mcp add --transport http relic5-site ${location.origin}/mcp\n\n# ${t("then ask", "แล้วพิมพ์ว่า")}:\n${t("Help me with the relic5 page, pairing", "ช่วยพาดูหน้า relic5 รหัสจับคู่")} ${me.id}`,
      t("It holds public notes about relic5, and nobody's sessions.", "ในนั้นมีแต่เอกสารสาธารณะของ relic5 ไม่มีบทสนทนาของใคร")],
    repo: [t("Ask the repo", "ถาม repo เอง"), t("Only want answers? Your AI can read the repo, without this page.", "อยากได้แค่คำตอบ ให้ AI อ่าน repo ได้เลย ไม่ต้องต่อกับหน้านี้"), () => `git clone https://github.com/Soul-Brews-Studio/relic5 && cd relic5\nclaude -p "${t("What is relic5, and what leaves my machine?", "relic5 คืออะไร และส่งอะไรออกจากเครื่องฉันบ้าง")}"`,
      t("codex exec and agy -p work too.", "ใช้ codex exec หรือ agy -p แทนได้")],
  };
  let tab = "ai";
  function draw() {
    const on = state === "on", label = { off: "", wait: t("Waiting for your AI", "รอ AI ต่อเข้ามา"), on: t("Your AI is here", "AI ต่อแล้ว"), lost: t("The line is broken, trying again", "สายหลุด กำลังต่อใหม่") }[state];
    bubble.dataset.state = state; bubble.replaceChildren(el("b", { textContent: "Ψ", ariaHidden: "true" }), el("span", { textContent: state === "off" ? t("Let your AI help", "ให้ AI ช่วย") : label }));
    bubble.setAttribute("aria-expanded", String(!box.hidden || dialog.open));
    line.dataset.state = state; line.textContent = label;
    if (!dialog.open || !me) return;
    const [, lead, code, after] = TABS[tab], pre = el("pre", { textContent: code(), tabIndex: 0 }), status = el("p", { className: "help-line", textContent: on ? t("Connected. You can close this window.", "ต่อแล้ว ปิดหน้าต่างนี้ได้เลย") : t("Waiting for your AI…", "รอ AI ต่อเข้ามา…") });
    pre.dataset.tour = "brief"; status.dataset.tour = "status"; status.dataset.state = state; status.setAttribute("role", "status");
    const close = el("button", { type: "button", className: "help-x", textContent: "✕", ariaLabel: t("Close", "ปิด"), onclick: () => dialog.close() }); close.dataset.tour = "close";
    const title = el("h2", { textContent: on ? t("Your AI is here", "AI ต่อแล้ว") : t("Let your AI help", "ให้ AI ช่วย"), id: "help-title" }); title.dataset.tour = "title";
    const copy = el("button", { type: "button", className: "btn primary", textContent: t("Copy", "คัดลอก") }); copy.dataset.tour = "copy";
    copy.onclick = async () => { try { await navigator.clipboard.writeText(code()); copy.textContent = t("Copied", "คัดลอกแล้ว"); } catch { getSelection().selectAllChildren(pre); copy.textContent = t("Press Ctrl or ⌘ + C", "กด Ctrl หรือ ⌘ + C"); } };
    const tabs = el("div", { className: "help-tabs", role: "tablist" }, ...Object.keys(TABS).map((k) => { const b = el("button", { type: "button", role: "tab", textContent: TABS[k][0], ariaSelected: String(k === tab), onclick: () => { tab = k; draw(); dialog.querySelector('[aria-selected="true"]')?.focus(); } }); b.dataset.tour = "tab-" + k; return b; }));
    dialog.replaceChildren(el("header", {}, el("b", { textContent: "Ψ", ariaHidden: "true" }), title, close), tabs, el("p", { textContent: lead }), pre, copy, el("p", { className: "help-small", textContent: after }), status);
  }
  function show(who, words) { log.append(el("p", { className: "help-msg " + who, textContent: words })); while (log.children.length > 30) log.firstChild.remove(); log.scrollTop = log.scrollHeight; }

  // ---- the line
  function open() {
    if (!me) { me = { id: crypto.randomUUID(), key: crypto.randomUUID(), said: [], unread: [] }; store.set(me); }
    const s = (ws = new WebSocket(`${location.origin.replace(/^http/, "ws")}/helper/ws?id=${me.id}&key=${me.key}`));
    s.onopen = () => { tries = 0; if (state !== "on") state = me.met ? "on" : "wait"; draw(); clearInterval(beat); beat = setInterval(() => s.readyState === 1 && s.send("ping"), 30_000); };
    s.onmessage = async (e) => {
      if (e.data === "pong") return;
      let m; try { m = JSON.parse(e.data); } catch { return; }
      if (!m?.id || s !== ws || leaving) return;                                        // leaving: the server asks the next page again
      if (state !== "on") { state = "on"; me.met = true; store.set(me); box.hidden = false; draw(); }
      let r; try { if (!Object.hasOwn(OPS, m.op)) throw new Error("no such op; there are: " + Object.keys(OPS).join(", ")); r = { ok: true, result: await OPS[m.op](m.args ?? {}) }; } catch (x) { r = { ok: false, error: String(x?.message ?? x) }; }
      const after = r.result?.after; if (after) delete r.result.after;
      if (s.readyState === 1) s.send(JSON.stringify({ id: m.id, ...r }));
      if (r.result?.going || r.result?.address && r.result.clicked) leaving = r.result.leaves ?? true;
      if (after) setTimeout(after, 250);                                                 // the answer first, then the page may change
    };
    s.onclose = (e) => {
      if (s !== ws) return;
      clearInterval(beat);
      if (e.code === 4000 || e.code === 1008) { stop(); show("note", t("The pairing has ended.", "การจับคู่หมดอายุแล้ว")); return; }
      state = "lost"; draw();
      if (++tries > 8) return stop();
      setTimeout(() => s === ws && open(), Math.min(1000 * 2 ** tries, 20_000));
    };
  }
  function stop() {
    const s = ws; ws = null; me = null; state = "off"; store.set(null); clearInterval(beat); ears.splice(0).forEach((f) => f());
    s?.close(); cursor.hidden = true; box.hidden = true; log.replaceChildren(); if (dialog.open) dialog.close(); draw();
  }

  // ---- what an AI may do here
  const seen = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && (e.checkVisibility?.({ visibilityProperty: true }) ?? true); };
  const mine = (e) => e.closest(".help-box, .help-cursor, .help-open");                  // the AI's own box is the reader's: Stop is not for the AI
  function find(selector) {
    if (typeof selector !== "string" || !selector || selector.length > 200) throw new Error("selector?");
    let all; try { all = [...document.querySelectorAll(selector)]; } catch { throw new Error("not a selector: " + selector); }
    const e = all.find((x) => seen(x) && !mine(x)); if (!e) throw new Error("nothing to see for: " + selector);
    if (dialog.open && !dialog.contains(e)) throw new Error("the window is open: click [data-tour=close] first");
    return e;
  }
  const words = (s, n = 160) => String(s ?? "").slice(0, n);
  async function glide(e, say) {
    let r = e.getBoundingClientRect();
    if (r.top < 80 || Math.min(r.bottom, r.top + 160) > innerHeight - 120) {
      e.scrollIntoView({ block: r.height > innerHeight / 2 ? "start" : "center", behavior: still ? "auto" : "smooth" });
      for (let y = -1, n = 0; n < 25 && y !== scrollY; n++) { y = scrollY; await wait(90); }      // until the page stands still
      r = e.getBoundingClientRect();
    }
    const layer = dialog.open ? dialog : document.body; if (cursor.parentNode !== layer) layer.append(cursor);   // a dialog lies above everything else
    const x = Math.max(8, Math.min(innerWidth - 24, r.left + Math.min(r.width / 2, 220))), y = Math.max(8, Math.min(innerHeight - 24, r.top + Math.min(r.height / 2, 120)));
    cursor.hidden = false; cursor.classList.toggle("left", x > innerWidth * 0.6); cursor.lastChild.textContent = words(say); cursor.lastChild.hidden = !say;
    cursor.offsetWidth; cursor.style.transform = `translate(${x}px, ${y}px)`;
    if (!still) await wait(620);
    return { x: Math.round(x), y: Math.round(y), text: words(e.innerText, 120) };
  }
  const go = (path) => { if (me) location.href = path; setTimeout(() => { leaving = false; }, 5000); };
  const OPS = {
    hello: () => ({ site: "relic5", language: document.documentElement.lang, title: document.title, address: location.origin + location.pathname, window_open: dialog.open,
      sections: [...document.querySelectorAll("section[id]")].map((s) => ({ selector: "#" + s.id, title: words(s.querySelector("h2")?.innerText, 120) })), ops: Object.keys(OPS) }),
    page: ({ max }) => { const root = document.querySelector("main") ?? document.body; return { scroll: Math.round(scrollY), height: document.documentElement.scrollHeight, view: [innerWidth, innerHeight],
      links: [...root.querySelectorAll("a[href]")].slice(0, 60).map((a) => ({ text: words(a.innerText, 60), href: a.href })), text: words(root.innerText, Math.min(Number(max) || 6000, 9000)) }; },
    point: async ({ selector, say }) => ({ pointed: await glide(find(selector), say) }),
    tour: async ({ points }) => { if (!Array.isArray(points) || !points.length || points.length > 12) throw new Error("points: 1 to 12"); const done = [], end = Date.now() + 28_000;
      for (const p of points) { if (!me || Date.now() > end) break; done.push(await glide(find(p?.selector), p?.say)); await wait(Math.min(Math.max(Number(p?.pause_ms) || 900, 200), 4000)); } return { pointed: done }; },
    click: async ({ selector, say }) => {
      const e = find(selector).closest("a[href], button, summary"); if (!e || mine(e)) throw new Error("not a button or a link");
      const at = await glide(e, say);
      if (e.localName !== "a") return { clicked: at, after: () => e.click() };
      const to = new URL(e.href); if (to.origin !== location.origin) throw new Error("that link leaves the website; tell the person the address: " + to.href);
      const here = to.pathname === location.pathname && !!to.hash;
      return { clicked: at, address: to.href, leaves: !here, after: () => (here ? e.click() : go(to.href)) };
    },
    scroll: ({ selector, by }) => { if (selector) find(selector).scrollIntoView({ block: "start", behavior: still ? "auto" : "smooth" }); else scrollBy({ top: Math.max(-5000, Math.min(5000, Number(by) || 0)), behavior: still ? "auto" : "smooth" }); return { ok: true }; },
    goto: ({ path }) => { if (path !== "/" && path !== "/th/") throw new Error('path: "/" or "/th/"'); return { going: path, after: () => go(path) }; },
    inbox: async ({ wait_ms }) => { if (!me.unread.length) await new Promise((ok) => { ears.push(ok); setTimeout(ok, Math.max(0, Math.min(25_000, Number(wait_ms) || 0))); }); const messages = me?.unread.splice(0) ?? []; if (me) store.set(me); return { messages }; },
    reply: ({ text }) => { if (!text) throw new Error("text?"); box.hidden = false; show("ai", words(text, 1200)); me.said.push(["ai", words(text, 1200)]); me.said = me.said.slice(-20); store.set(me); draw(); return { shown: true }; },
    hide: () => { cursor.hidden = true; return { hidden: true }; },
  };

  // ---- put it on the page
  cursor.innerHTML = '<svg width="26" height="26" viewBox="0 0 26 26"><path d="M3 2l19 9-8 2.6L10.5 22z"/></svg>'; cursor.append(el("span"));
  const form = el("form", { onsubmit: (e) => { e.preventDefault(); const v = input.value.trim(); if (!v || !me) return; me.unread.push({ text: v, at: new Date().toISOString() }); show("you", v); me.said.push(["you", v]); me.said = me.said.slice(-20); store.set(me); input.value = ""; ears.splice(0).forEach((f) => f()); } },
    input, el("button", { type: "submit", className: "btn primary", textContent: t("Send", "ส่ง") }));
  box.append(el("header", {}, line, el("button", { type: "button", className: "help-stop", textContent: t("Stop", "หยุด AI"), onclick: stop })), log, form,
    el("button", { type: "button", className: "help-again", textContent: t("Show the pairing again", "ดูรหัสจับคู่อีกครั้ง"), onclick: () => start() }));
  function start() { if (!me) open(); box.hidden = true; if (!dialog.open) dialog.showModal(); draw(); }
  bubble.onclick = () => { if (state === "off") return start(); box.hidden = !box.hidden; draw(); if (!box.hidden) input.focus(); };
  dialog.setAttribute("aria-labelledby", "help-title");
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  dialog.addEventListener("close", () => { document.body.append(cursor); cursor.hidden = true; if (state !== "off") box.hidden = false; draw(); });
  addEventListener("DOMContentLoaded", () => {
    document.body.append(bubble, box, dialog, cursor); draw();
    for (const b of document.querySelectorAll("[data-help]")) { b.hidden = false; b.addEventListener("click", start); }
    const kept = store.get();                                                          // the same tab on the next page of the site, or after a reload
    if (kept?.id) { me = { said: [], unread: [], ...kept }; me.said.forEach(([w, s]) => show(w, s)); box.hidden = !me.met; open(); }
  });
})();
