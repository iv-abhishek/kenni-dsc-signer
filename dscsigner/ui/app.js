"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.hash.replace(/^#/, ""));
  const LAUNCH_CODE = params.get("t") || "";
  let TOKEN = "";
  const initialPath = params.get("open");
  try { history.replaceState(null, "", "/"); } catch (e) { /* keep going */ }

  const state = {
    doc: null,
    page: 0,
    zoom: 1,
    box: [0.56, 0.84, 0.93, 0.94], // fractions of the page: x0, y0, x1, y1
    boxPlaced: true,
    drivers: [],
    certs: [], // flattened: {key, cert, token, driver}
    selected: null,
    output: "",
    busy: false,
    pinMode: null,
  };

  // ------------------------------------------------------------- helpers

  async function api(path, body) {
    let res;
    try {
      res = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-DSC-Token": TOKEN },
        body: JSON.stringify(body || {}),
      });
    } catch (e) {
      return { ok: false, error: "The app is not responding. Quit and open it again." };
    }
    try { return await res.json(); } catch (e) { return { ok: false, error: "Unexpected reply from the app." }; }
  }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function fmtDate(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return iso || "";
    return d.toLocaleDateString(undefined, { day: "2-digit", month: "short", year: "numeric" });
  }

  function fmtDateTime(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return iso || "";
    return d.toLocaleString(undefined, { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function banner(kind, lines, action) {
    const b = $("banner");
    b.className = "banner " + kind;
    b.replaceChildren();
    lines.forEach((l, i) => b.appendChild(el("div", i ? "path" : "", l)));
    if (action) {
      const btn = el("button", "btn small", action.label);
      btn.addEventListener("click", action.run);
      b.appendChild(btn);
    }
  }
  function clearBanner() { $("banner").className = "banner hidden"; }

  function setBusy(on) {
    state.busy = on;
    document.body.classList.toggle("busy", on);
    updateSignButton();
  }

  // ------------------------------------------------------------ document

  function setDoc(doc, keepPage) {
    state.doc = doc;
    state.page = keepPage ? Math.min(state.page, doc.page_count - 1) : 0;
    state.output = doc.suggested_output;
    $("docName").textContent = doc.name;
    $("docName").title = doc.path || doc.name;
    $("empty").classList.add("hidden");
    $("pageWrap").classList.remove("hidden");
    $("pager").classList.remove("hidden");
    $("outPath").textContent = state.output;
    $("outPath").classList.remove("muted");
    $("changeOutBtn").disabled = false;
    renderPage();
    loadSignatures();
    updateSignButton();
  }

  async function openDialog() {
    if (state.busy) return;
    const res = await api("/api/open-dialog");
    if (res.cancelled) return;
    if (!res.ok) return banner("err", [res.error]);
    clearBanner();
    state.boxPlaced = true;
    setDoc(res.doc);
  }

  async function openPath(path) {
    const res = await api("/api/open-path", { path });
    if (!res.ok) return banner("err", [res.error]);
    setDoc(res.doc);
  }

  async function uploadFile(file) {
    if (!/\.pdf$/i.test(file.name)) return banner("err", ["Only PDF files can be signed."]);
    setBusy(true);
    let res;
    try {
      const r = await fetch("/api/upload?name=" + encodeURIComponent(file.name), {
        method: "POST", headers: { "X-DSC-Token": TOKEN, "Content-Type": "application/pdf" }, body: file,
      });
      res = await r.json();
    } catch (e) { res = { ok: false, error: "Could not read that file." }; }
    setBusy(false);
    if (!res.ok) return banner("err", [res.error]);
    clearBanner();
    state.boxPlaced = true;
    setDoc(res.doc);
  }

  async function loadSignatures() {
    const doc = state.doc;
    $("existingPanel").classList.add("hidden");
    const res = await api("/api/signatures", { doc: doc.id });
    if (state.doc !== doc || !res.ok || !res.signatures.length) return;
    const list = $("existingList");
    list.replaceChildren();
    res.signatures.forEach((s) => {
      const row = el("div", "existing");
      row.appendChild(el("b", "", s.signer || "Unknown signer"));
      if (s.time) row.appendChild(el("div", "muted", "Signed " + fmtDateTime(s.time)));
      if (s.issuer) row.appendChild(el("div", "muted", "Issued by " + s.issuer));
      if (s.intact === true) row.appendChild(el("div", "state-ok", "Unchanged since signing"));
      else if (s.intact === false) row.appendChild(el("div", "state-bad", "Changed after signing, or signature damaged"));
      else row.appendChild(el("div", "muted", "Could not be checked"));
      list.appendChild(row);
    });
    $("existingPanel").classList.remove("hidden");
  }

  // -------------------------------------------------------------- viewer

  function pageSize() {
    const p = state.doc.pages[state.page];
    const viewer = $("viewer");
    const avail = Math.max(320, viewer.clientWidth - 48);
    const fit = Math.min(avail, 1000);
    const width = Math.round(fit * state.zoom);
    return { width, height: Math.round(width * p.height / p.width) };
  }

  function renderPage() {
    if (!state.doc) return;
    const { width, height } = pageSize();
    const wrap = $("pageWrap");
    wrap.style.width = width + "px";
    wrap.style.height = height + "px";
    const px = Math.min(3000, Math.round(width * (window.devicePixelRatio || 1)));
    $("pageImg").src = "/api/page?doc=" + state.doc.id + "&n=" + state.page + "&w=" + px + "&t=" + encodeURIComponent(TOKEN);
    $("pageLabel").textContent = "Page " + (state.page + 1) + " of " + state.doc.page_count;
    $("prevBtn").disabled = state.page === 0;
    $("nextBtn").disabled = state.page >= state.doc.page_count - 1;
    drawBox();
  }

  function boxShownOnThisPage() {
    if (!$("visibleChk").checked || !state.doc) return false;
    const scope = $("scopeSel").value;
    if (scope === "first") return state.page === 0;
    if (scope === "last") return state.page === state.doc.page_count - 1;
    return true;
  }

  function drawBox() {
    const box = $("sigBox");
    const canDraw = boxShownOnThisPage();
    const show = canDraw && state.boxPlaced;
    box.classList.toggle("hidden", !show);
    $("pageWrap").classList.toggle("no-draw", !canDraw);
    if (!show) return;
    const [x0, y0, x1, y1] = state.box;
    box.style.left = (x0 * 100) + "%";
    box.style.top = (y0 * 100) + "%";
    box.style.width = ((x1 - x0) * 100) + "%";
    box.style.height = ((y1 - y0) * 100) + "%";
    const sel = state.selected;
    $("sigName").textContent = sel ? sel.cert.cn : "Your certificate name";
    const extra = [];
    if ($("reasonInp").value.trim()) extra.push("Reason: " + $("reasonInp").value.trim());
    if ($("locationInp").value.trim()) extra.push("Location: " + $("locationInp").value.trim());
    extra.push("Date: (time of signing)");
    const holder = $("sigExtra");
    holder.replaceChildren();
    extra.forEach((t) => holder.appendChild(el("div", "", t)));
  }

  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  let drag = null;

  function pointerFrac(ev) {
    const r = $("pageWrap").getBoundingClientRect();
    return [clamp((ev.clientX - r.left) / r.width, 0, 1), clamp((ev.clientY - r.top) / r.height, 0, 1)];
  }

  function onPointerDown(ev) {
    if (!state.doc || state.busy || ev.button !== 0 || !boxShownOnThisPage()) return;
    const [fx, fy] = pointerFrac(ev);
    const target = ev.target;
    if (target === $("sigHandle")) drag = { mode: "resize" };
    else if ($("sigBox").contains(target)) drag = { mode: "move", dx: fx - state.box[0], dy: fy - state.box[1] };
    else drag = { mode: "draw", sx: fx, sy: fy, prev: state.box.slice(), prevPlaced: state.boxPlaced };
    $("pageWrap").setPointerCapture(ev.pointerId);
    ev.preventDefault();
  }

  function onPointerMove(ev) {
    if (!drag) return;
    const [fx, fy] = pointerFrac(ev);
    const b = state.box;
    if (drag.mode === "draw") {
      state.box = [Math.min(drag.sx, fx), Math.min(drag.sy, fy), Math.max(drag.sx, fx), Math.max(drag.sy, fy)];
      state.boxPlaced = true;
    } else if (drag.mode === "move") {
      const w = b[2] - b[0], h = b[3] - b[1];
      const x0 = clamp(fx - drag.dx, 0, 1 - w), y0 = clamp(fy - drag.dy, 0, 1 - h);
      state.box = [x0, y0, x0 + w, y0 + h];
    } else {
      state.box = [b[0], b[1], Math.max(b[0] + 0.05, fx), Math.max(b[1] + 0.02, fy)];
    }
    drawBox();
  }

  function onPointerUp() {
    if (!drag) return;
    const b = state.box;
    if (drag.mode === "draw" && (b[2] - b[0] < 0.05 || b[3] - b[1] < 0.02)) { state.box = drag.prev; state.boxPlaced = drag.prevPlaced; } // a click, not a drag
    drag = null;
    drawBox();
    updateSignButton();
  }

  // -------------------------------------------------------------- tokens

  async function refreshTokens(quiet) {
    const list = $("tokenList");
    if (!quiet) { list.replaceChildren(el("div", "note", "Looking for tokens…")); }
    $("refreshBtn").disabled = true;
    const res = await api("/api/tokens");
    $("refreshBtn").disabled = false;
    if (!res.ok) { list.replaceChildren(el("div", "error", res.error)); return; }
    state.drivers = res.drivers;
    renderTokens();
  }

  function certKey(driver, token, cert) { return [driver.path, token.serial, cert.fingerprint].join("|"); }

  function renderTokens() {
    const list = $("tokenList");
    list.replaceChildren();
    state.certs = [];
    let tokenCount = 0;
    const failed = [];
    state.drivers.forEach((driver) => {
      if (!driver.ok) { if (driver.custom && driver.code !== "unsafe_driver") failed.push(driver); return; }
      driver.tokens.forEach((token) => {
        tokenCount++;
        const head = el("div", "token-head");
        head.appendChild(el("span", "", (token.label || "Token") + " · " + driver.brand));
        list.appendChild(head);
        const f = token.flags;
        if (f.pin_locked) list.appendChild(el("div", "error", "This token's PIN is locked. Unlock it with the vendor's tool or your DSC provider."));
        else if (f.pin_final_try) list.appendChild(el("div", "note warn", "Only ONE PIN attempt is left on this token before it locks."));
        else if (f.pin_count_low) list.appendChild(el("div", "note warn", "A wrong PIN was entered recently. Few attempts are left before this token locks."));
        const signing = token.certs.filter((c) => !c.is_ca);
        if (!signing.length) {
          if (token.certs_need_pin) {
            const note = el("div", "note", "This token shows its certificates only after the PIN. ");
            const b = el("button", "link", "Enter PIN to read them");
            b.addEventListener("click", () => openPin("unlock", { driver, token }));
            note.appendChild(b);
            list.appendChild(note);
          } else {
            list.appendChild(el("div", "note", token.cert_error || "No certificate found on this token."));
          }
          return;
        }
        signing.forEach((cert) => {
          const key = certKey(driver, token, cert);
          const usable = cert.can_sign && !cert.expired && !cert.not_yet_valid && !f.pin_locked;
          const entry = { key, cert, token, driver, usable };
          state.certs.push(entry);
          const card = el("label", "cert" + (usable ? "" : " disabled"));
          const radio = el("input");
          radio.type = "radio"; radio.name = "cert"; radio.disabled = !usable;
          radio.addEventListener("change", () => selectCert(entry));
          card.appendChild(radio);
          const body = el("div");
          const name = el("div", "cert-name", cert.cn);
          if (cert.expired) name.appendChild(el("span", "tag err", "Expired"));
          else if (cert.not_yet_valid) name.appendChild(el("span", "tag err", "Not valid yet"));
          else if (!cert.can_sign) name.appendChild(el("span", "tag warn", "Not for signing"));
          body.appendChild(name);
          if (cert.org) body.appendChild(el("div", "cert-meta", cert.org));
          body.appendChild(el("div", "cert-meta", "Issued by " + cert.issuer_cn));
          body.appendChild(el("div", "cert-meta", "Valid until " + fmtDate(cert.not_after)));
          card.appendChild(body);
          card.dataset.key = key;
          entry.card = card; entry.radio = radio;
          list.appendChild(card);
        });
      });
    });
    failed.forEach((d) => list.appendChild(el("div", "note warn", d.brand + ": " + d.error)));
    // Drivers held back because other accounts on this Mac could modify them.
    state.drivers.filter((d) => d.code === "unsafe_driver").forEach((d) => {
      const note = el("div", "note warn");
      note.appendChild(el("div", "", d.brand + " driver found, but not loaded: " + d.error + ". Some vendor installers leave it this way."));
      const b = el("button", "link", "Use this driver");
      b.addEventListener("click", async () => {
        const res = await api("/api/accept-driver", { path: d.path });
        if (!res.ok) return banner("err", [res.error]);
        refreshTokens(false);
      });
      note.appendChild(b);
      note.appendChild(el("div", "cert-meta", "The app remembers this exact file and asks again if it ever changes."));
      note.title = d.path;
      list.appendChild(note);
    });
    if (!tokenCount) {
      const installed = state.drivers.filter((d) => d.ok).length;
      list.appendChild(el("div", "note", installed
        ? "No token detected. Plug in your USB token, then press Refresh."
        : "No token driver found on this Mac. Install your token's Mac driver, then press Refresh."));
      // Say what was checked, so a driver problem is visible.
      state.drivers.filter((d) => d.code !== "unsafe_driver").forEach((d) => {
        const what = d.ok
          ? "driver loaded, no token seen" + (d.slots_total >= 0 ? " (" + d.slots_total + " slot" + (d.slots_total === 1 ? "" : "s") + ")" : "")
          : (d.error || "could not be checked");
        const row = el("div", "cert-meta", d.brand + ": " + what);
        row.title = d.path;
        list.appendChild(row);
      });
    }
    const usable = state.certs.filter((c) => c.usable);
    const prev = state.selected && usable.find((c) => c.key === state.selected.key);
    if (prev) selectCert(prev);
    else if (usable.length === 1) selectCert(usable[0]);
    else selectCert(null);
  }

  function selectCert(entry) {
    state.selected = entry;
    state.certs.forEach((c) => {
      c.card.classList.toggle("selected", c === entry);
      c.radio.checked = c === entry;
    });
    drawBox();
    updateSignButton();
  }

  // ---------------------------------------------------------------- sign

  function whyNotReady() {
    if (state.busy) return "Working…";
    if (!state.doc) return "Open a PDF to begin.";
    if (!state.selected) return state.certs.some((c) => c.usable) ? "Choose a certificate." : "Plug in your token and press Refresh.";
    if ($("visibleChk").checked && !state.boxPlaced) return "Drag on the page to place the next signature box.";
    return "";
  }

  function updateSignButton() {
    const why = whyNotReady();
    $("signBtn").disabled = !!why;
    $("signWhy").textContent = why;
    const n = state.doc && $("visibleChk").checked && $("scopeSel").value === "all" ? state.doc.page_count : 1;
    $("signBtn").textContent = n > 1 ? "Sign PDF (" + n + " pages)" : "Sign PDF";
  }

  function openPin(mode, ctx) {
    state.pinMode = { mode, ctx };
    const token = mode === "sign" ? state.selected.token : ctx.token;
    const tokenPrompt = token.flags.protected_auth;
    $("pinTitle").textContent = mode === "sign" ? "Enter token PIN to sign" : "Enter token PIN";
    $("pinOk").textContent = mode === "sign" ? "Sign" : "Continue";
    $("pinInfo").textContent = tokenPrompt
      ? "This token asks for the PIN in its own window or on its keypad. Press " + $("pinOk").textContent + " and enter it there."
      : (mode === "sign" ? "Signing as " + state.selected.cert.cn + " with " + (token.label || "your token") + "." : "Token: " + (token.label || ""));
    $("pinInp").classList.toggle("hidden", tokenPrompt);
    $("pinInp").value = "";
    $("pinErr").classList.add("hidden");
    const w = $("pinWarn");
    w.classList.toggle("hidden", !(token.flags.pin_final_try || token.flags.pin_count_low));
    w.textContent = token.flags.pin_final_try
      ? "Only ONE attempt is left. A wrong PIN now will lock the token."
      : "Few PIN attempts are left on this token. Type carefully.";
    $("pinOk").disabled = false; $("pinCancel").disabled = false;
    $("pinDlg").showModal();
    if (!tokenPrompt) $("pinInp").focus();
  }

  function pinError(msg) {
    const e = $("pinErr");
    e.textContent = msg; e.classList.remove("hidden");
    $("pinOk").disabled = false; $("pinCancel").disabled = false;
    $("pinInp").value = "";
    if (!$("pinInp").classList.contains("hidden")) $("pinInp").focus();
  }

  async function submitPin(ev) {
    ev.preventDefault();
    const { mode, ctx } = state.pinMode;
    const token = mode === "sign" ? state.selected.token : ctx.token;
    const tokenPrompt = token.flags.protected_auth;
    const pin = $("pinInp").value;
    if (!tokenPrompt && !pin) return pinError("Enter the token PIN.");
    $("pinOk").disabled = true; $("pinCancel").disabled = true;
    $("pinErr").classList.add("hidden");
    $("pinInp").value = "";
    if (mode === "unlock") {
      const res = await api("/api/unlock-certs", { lib: ctx.driver.path, serial: token.serial, pin });
      if (!res.ok) return pinError(res.error);
      const fresh = (res.tokens || []).find((t) => t.serial === token.serial);
      if (fresh) { token.certs = fresh.certs; token.certs_need_pin = false; token.flags = fresh.flags; }
      $("pinDlg").close();
      renderTokens();
      return;
    }
    const sel = state.selected;
    setBusy(true);
    const res = await api("/api/sign", {
      doc: state.doc.id,
      lib: sel.driver.path,
      slot_id: sel.token.slot_id,
      serial: sel.token.serial,
      cert_id: sel.cert.id,
      cert_fingerprint: sel.cert.fingerprint,
      pin: tokenPrompt ? null : pin,
      use_token_prompt: tokenPrompt,
      output: state.output,
      visible: $("visibleChk").checked,
      box: state.box,
      page: state.page,
      scope: $("scopeSel").value,
      reason: $("reasonInp").value.trim(),
      location: $("locationInp").value.trim(),
    });
    setBusy(false);
    if (!res.ok) {
      if (res.code === "pin_incorrect" || res.code === "cancelled" || res.code === "login_required") {
        pinError(res.error);
        refreshTokens(true);
        return;
      }
      $("pinDlg").close();
      banner("err", ["Not signed. " + res.error]);
      if (res.code === "pin_locked" || res.code === "no_token" || res.code === "no_cert") refreshTokens(true);
      return;
    }
    $("pinDlg").close();
    const out = res.output;
    state.boxPlaced = false; // the real stamp is on the page now
    setDoc(res.doc, true);
    $("banner").parentElement.scrollTop = 0;
    banner("ok", [
      "Signed by " + res.signer + (res.signatures > 1 ? " on " + res.signatures + " pages." : "."),
      out,
    ], { label: "Show in Finder", run: () => api("/api/reveal", { path: out }) });
  }

  // -------------------------------------------------------------- wiring

  $("openBtn").addEventListener("click", openDialog);
  $("openBtn2").addEventListener("click", openDialog);
  $("prevBtn").addEventListener("click", () => { if (state.page > 0) { state.page--; renderPage(); } });
  $("nextBtn").addEventListener("click", () => { if (state.doc && state.page < state.doc.page_count - 1) { state.page++; renderPage(); } });
  $("zoomIn").addEventListener("click", () => { state.zoom = Math.min(3, state.zoom * 1.2); renderPage(); });
  $("zoomOut").addEventListener("click", () => { state.zoom = Math.max(0.4, state.zoom / 1.2); renderPage(); });
  $("zoomFit").addEventListener("click", () => { state.zoom = 1; renderPage(); });
  $("refreshBtn").addEventListener("click", () => refreshTokens(false));
  $("visibleChk").addEventListener("change", () => {
    $("visibleOpts").classList.toggle("hidden", !$("visibleChk").checked);
    drawBox(); updateSignButton();
  });
  $("scopeSel").addEventListener("change", () => { drawBox(); updateSignButton(); });
  $("reasonInp").addEventListener("input", drawBox);
  $("locationInp").addEventListener("input", drawBox);
  $("signBtn").addEventListener("click", () => { if (!whyNotReady()) { clearBanner(); openPin("sign"); } });
  $("pinForm").addEventListener("submit", submitPin);
  $("pinCancel").addEventListener("click", () => { $("pinInp").value = ""; $("pinDlg").close(); });
  $("pinDlg").addEventListener("cancel", (ev) => { if (state.busy) ev.preventDefault(); else $("pinInp").value = ""; });
  $("changeOutBtn").addEventListener("click", async () => {
    const res = await api("/api/choose-output", { doc: state.doc.id, current: state.output });
    if (res.ok && res.path) { state.output = res.path; $("outPath").textContent = res.path; }
    else if (!res.ok) banner("err", [res.error]);
  });
  $("addDriverBtn").addEventListener("click", async () => {
    const res = await api("/api/add-driver", {});
    if (res.cancelled) return;
    if (!res.ok) return banner("err", [res.error]);
    refreshTokens(false);
  });

  const wrap = $("pageWrap");
  wrap.addEventListener("pointerdown", onPointerDown);
  wrap.addEventListener("pointermove", onPointerMove);
  wrap.addEventListener("pointerup", onPointerUp);
  wrap.addEventListener("pointercancel", onPointerUp);

  let resizeTimer = null;
  window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(renderPage, 150); });
  document.addEventListener("keydown", (ev) => {
    if ($("pinDlg").open || /INPUT|SELECT|TEXTAREA/.test(ev.target.tagName)) return;
    if (ev.key === "ArrowLeft" || ev.key === "PageUp") $("prevBtn").click();
    if (ev.key === "ArrowRight" || ev.key === "PageDown") $("nextBtn").click();
    if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "o") { ev.preventDefault(); openDialog(); }
  });

  let dragDepth = 0;
  const hasFiles = (ev) => ev.dataTransfer && Array.from(ev.dataTransfer.types || []).includes("Files");
  window.addEventListener("dragenter", (ev) => { if (hasFiles(ev)) { dragDepth++; $("drop").classList.remove("hidden"); ev.preventDefault(); } });
  window.addEventListener("dragover", (ev) => { if (hasFiles(ev)) ev.preventDefault(); });
  window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) $("drop").classList.add("hidden"); });
  window.addEventListener("drop", (ev) => {
    ev.preventDefault(); dragDepth = 0; $("drop").classList.add("hidden");
    const file = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
    if (file && !state.busy) uploadFile(file);
  });

  async function start() {
    // Swap the one-time launch code for this session's token.
    try {
      const r = await fetch("/api/handshake", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code: LAUNCH_CODE }),
      });
      const res = await r.json();
      if (res.ok) TOKEN = res.token;
    } catch (e) { /* handled below */ }
    updateSignButton();
    if (!TOKEN) {
      banner("err", ["This window is no longer connected to the app. Quit Kenni DSC Signer and open it again."]);
      $("tokenList").replaceChildren();
      return;
    }
    refreshTokens(false);
    if (initialPath) openPath(initialPath);
  }
  start();
})();
