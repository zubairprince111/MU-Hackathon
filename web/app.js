/* Cha-Bagan Ops AI operator UI. Plain JS, no build step. Every number shown here
   comes from the API's projections; the UI decides nothing and never approves on its own.
   Times: stored UTC, displayed in Bangladesh Standard Time (UTC+6). */
"use strict";

const STATUSES = ["DETECTED", "ATTRIBUTING", "ATTRIBUTED", "NEEDS_REVIEW", "PLANNING", "AWAITING_APPROVAL",
  "EXECUTING", "VERIFYING", "RESOLVED", "ESCALATED"];
const STAGES = ["Collect", "Observe", "Correlate", "Attribute", "Decide", "Remediate", "Verify", "Learn"];
const NEEDS_HUMAN = ["AWAITING_APPROVAL", "NEEDS_REVIEW", "ESCALATED"];
const ROOM_TABS = [["observe", "Observe"], ["attribute", "Attribute"], ["impact", "Impact"], ["decide", "Decide"], ["history", "History"]];
const S = {
  incidents: [], views: {}, hist: {}, topo: {}, config: null, scenarios: null, health: null,
  tier: {}, flowAll: false, filter: "all", lastRun: "", sig: "",
  who: { name: localStorage.getItem("cbo-name") || "", role: localStorage.getItem("cbo-role") || "sre_on_call" },
};
const $ = (id) => document.getElementById(id);

// ------------------------------------------------------------------ helpers
function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function bst(iso) {
  if (!iso) return "—";
  const t = new Date(iso);
  if (isNaN(t)) return esc(iso);
  const s = new Date(t.getTime() + 6 * 3600 * 1000).toISOString();
  return `${s.slice(0, 10)} ${s.slice(11, 19)} BST`;
}
const has = (x) => x !== null && x !== undefined && !Number.isNaN(x);
const pct = (x, d = 2) => (has(x) ? `${(x * 100).toFixed(d)}%` : "n/a");
/* a success rate needs more digits the closer it is to 100% */
const rate = (x) => (has(x) ? pct(x, x >= 0.999 ? 3 : x >= 0.99 ? 2 : 1) : "n/a");
const burn = (x) => (has(x) ? `${Number(x).toFixed(1)}×` : "n/a");
const num = (x) => (has(x) ? Number(x).toLocaleString("en-US") : "n/a");
const dec = (x, d = 2) => (has(x) ? Number(x).toFixed(d) : "n/a");
const title = (s) => String(s || "").toLowerCase().replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase());

const ICONS = {
  overview: '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
  incidents: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  services: '<path d="m12 2 10 5-10 5L2 7l10-5Z"/><path d="m2 17 10 5 10-5"/><path d="m2 12 10 5 10-5"/>',
  replay: '<circle cx="12" cy="12" r="10"/><path d="m10 8 6 4-6 4V8Z"/>',
  health: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  collect: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/>',
  observe: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
  correlate: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
  attribute: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  decide: '<path d="m14 13-7.5 7.5a2.1 2.1 0 0 1-3-3L11 10"/><path d="m16 16 6-6"/><path d="m8 8 6-6"/><path d="m9 7 8 8"/><path d="m21 11-8-8"/>',
  remediate: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.8-3.8a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9l-3.8 3.8Z"/>',
  verify: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/>',
  learn: '<path d="M2 4h6a4 4 0 0 1 4 4v13a3 3 0 0 0-3-3H2Z"/><path d="M22 4h-6a4 4 0 0 0-4 4v13a3 3 0 0 1 3-3h7Z"/>',
  entry: '<circle cx="12" cy="5" r="3"/><circle cx="5" cy="19" r="3"/><circle cx="19" cy="19" r="3"/><path d="m10.5 7.5-4 9"/><path d="m13.5 7.5 4 9"/>',
  arrow: '<path d="M7 17 17 7"/><path d="M7 7h10v10"/>',
  chev: '<path d="m9 18 6-6-6-6"/>',
};
const icon = (name, size = 22) => `<svg class="i" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor"
  stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  let body = null;
  try { body = await res.json(); } catch (_) { /* empty body */ }
  if (!res.ok) {
    const err = new Error(body?.message || res.statusText);
    err.body = body; err.status = res.status;
    throw err;
  }
  return body;
}
function toast(err) {
  const t = $("toast");
  const b = err.body || {};
  t.innerHTML = b.error
    ? `<span class="code">${esc(err.status)} ${esc(b.error)}</span> ${esc(b.message)}<br><small>${esc(b.detail)}</small>`
    : esc(err.message || String(err));
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), 7000);
}
function evLink(id, label, inc) {
  return `<button type="button" class="ev" data-ev="${esc(id)}" data-inc="${esc(inc || route().id || focusId())}"
    title="Open the record">${esc(label || id)}</button>`;
}
function whoTag(role) {
  if (role === "agent") return `<span class="who-tag who-agent">Sardar (AI) proposed</span>`;
  if (role === "system") return `<span class="who-tag who-system">platform</span>`;
  return `<span class="who-tag who-human">human${role && role !== "human" ? ` · ${esc(role)}` : ""}</span>`;
}
function statusStyle(status) {
  if (status === "AWAITING_APPROVAL") return ["yellow", "Approval"];
  if (status === "NEEDS_REVIEW") return ["violet", "Review"];
  if (status === "ESCALATED") return ["red", "Escalated"];
  if (status === "RESOLVED") return ["green", "Resolved"];
  return ["gray", title(status)];
}
const dotFor = (s) => ({ yellow: "warn", violet: "warn", red: "bad", green: "ok" }[statusStyle(s)[0]] || "idle");

// ------------------------------------------------------------------ routing
function route() {
  const h = location.hash.replace(/^#\/?/, "");
  if (/^INC-/.test(h)) return { page: "incidents", id: h, tab: "observe" };  // old links
  const [page, id, tab] = h.split("/");
  const pages = ["overview", "incidents", "services", "replay", "health", "settings"];
  return { page: pages.includes(page) ? page : "overview", id: id || "", tab: tab || "" };
}
function activeIncidents() { return S.incidents.filter((i) => i.status !== "RESOLVED"); }
function focusId() {
  const r = route();
  if (r.id && r.id !== "human" && S.incidents.some((i) => i.id === r.id)) return r.id;
  const pool = activeIncidents().length ? activeIncidents() : S.incidents;
  return pool.at(-1)?.id || "";
}

// ------------------------------------------------------------------ data
async function refreshHealth() {
  const h = { ready: null, worker: null };
  try {
    const r = await fetch("/health/ready");
    h.ready = { ok: r.ok, ...(await r.json()) };
  } catch (_) { h.ready = { ok: false, status: "unreachable" }; }
  try { h.worker = await api("/health/worker"); } catch (_) { h.worker = null; }
  S.health = h;
  renderChrome();
}
async function refreshIncidents() {
  try { S.incidents = (await api("/incidents")).incidents; } catch (_) { /* banner shows the API state */ }
}
async function ensureIncident(id) {
  if (!id) return false;
  try {
    const view = await api(`/incidents/${encodeURIComponent(id)}`);
    if (S.views[id] && S.views[id].version === view.version) return false;
    const hist = await api(`/history/${encodeURIComponent(id)}`);
    S.views[id] = view; S.hist[id] = hist.events;
    if (!S.topo[id]) S.topo[id] = await api(`/incidents/${encodeURIComponent(id)}/topology`).catch(() => null);
    return true;
  } catch (e) { return false; }
}

// ------------------------------------------------------------------ chrome (rail, top bar, banner, footer)
function renderChrome() {
  const r = route();
  document.querySelectorAll("[data-page]").forEach((a) => {
    const on = a.dataset.page === r.page;
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  const initial = (S.who.name.trim()[0] || "?").toUpperCase();
  $("rail-me").textContent = initial;
  const names = { overview: "Overview", incidents: "Incidents", services: "Services", replay: "Replay", health: "Health", settings: "Settings" };
  const crumbs = [[`#/${r.page}`, names[r.page]]];
  if (r.page === "incidents" && r.id === "human") crumbs.push(["#/incidents/human", "Waiting for a human"]);
  else if (r.page === "incidents" && r.id) {
    crumbs.push([`#/incidents/${encodeURIComponent(r.id)}`, r.id]);
    const tab = ROOM_TABS.find(([k]) => k === (r.tab || "observe"));
    if (tab) crumbs.push([`#/incidents/${encodeURIComponent(r.id)}/${tab[0]}`, tab[1]]);
  }
  $("crumbs").innerHTML = `<ol>${crumbs.map(([href, label], i) => i === crumbs.length - 1
    ? `<li><span aria-current="page">${esc(label)}</span></li>` : `<li><a href="${href}">${esc(label)}</a></li>`).join("")}</ol>`;
  const waiting = S.incidents.filter((i) => NEEDS_HUMAN.includes(i.status)).length;
  $("bell").innerHTML = icon("bell", 24) + (waiting ? `<span class="count">${waiting}</span>` : "");
  $("bell").setAttribute("aria-label", `${waiting} incident${waiting === 1 ? "" : "s"} waiting for a human`);

  const h = S.health || {};
  const banners = [];
  if (h.ready && !h.ready.ok) banners.push(`<div class="bad">API not ready: ${esc(h.ready.status)}. Remediation is refused until the state store is reachable.</div>`);
  else if (h.ready && h.ready.remediation && h.ready.remediation !== "enabled") banners.push(`<div class="warn">Remediation ${esc(h.ready.remediation)}: actions are refused (fail-closed).</div>`);
  if (h.worker && h.worker.worker !== "up") banners.push(`<div class="warn">${esc(h.worker.message)}: new analysis waits in the queue (${num(h.worker.queue_depth)} queued). Incidents and history stay readable.</div>`);
  $("banner").innerHTML = banners.join("");

  const fx = S.config?.fixtures;
  $("foot-left").textContent = fx ? `${title(fx.label)} data · ${fx.reading} reading · times in BST (UTC+6)` : "Loading…";
  const w = h.worker;
  $("foot-right").innerHTML = !w ? `<span class="dot bad"></span>Worker health unknown`
    : `<span class="dot ${w.worker === "up" ? "ok" : "warn"}"></span>${w.worker === "up" ? "Worker ready" : esc(w.message)} · Queue ${num(w.queue_depth)}`
      + (h.ready?.instance ? ` · served by ${esc(h.ready.instance)}` : "");
}

// ------------------------------------------------------------------ pipeline stages (from the incident's own state)
function stages(v) {
  const executed = Object.values(v.plan?.actions || {}).some((a) => ["executed", "executing", "applied"].includes(a.state));
  const at = {
    DETECTED: 1, ATTRIBUTING: 2, ATTRIBUTED: 4, NEEDS_REVIEW: 3, PLANNING: 4, AWAITING_APPROVAL: 4,
    EXECUTING: 5, VERIFYING: 6, RESOLVED: 8,
  };
  let cur = at[v.status];
  if (v.status === "ESCALATED") cur = v.verification ? 6 : executed ? 5 : v.plan ? 4 : v.cause ? 4 : 3;
  const state = { AWAITING_APPROVAL: "waiting", NEEDS_REVIEW: "blocked", ESCALATED: "blocked" }[v.status] || "active";
  return { cur: cur ?? 0, state };
}
function stepper(v, light) {
  const { cur, state } = stages(v);
  return `<ol class="stepper${light ? " light" : ""}" aria-label="Pipeline stage">${STAGES.map((s, i) => {
    const cls = i < cur ? "done" : i === cur ? `current${state === "blocked" ? " blocked" : ""}` : "";
    const word = i < cur ? "done" : i === cur ? (state === "blocked" ? "stopped here" : state === "waiting" ? "waiting for a human" : "in progress") : "not reached";
    return `<li class="${cls}"${i === cur ? ' aria-current="step"' : ""}><span class="c">${icon(i < cur ? "check" : s.toLowerCase(), 18)}</span>
      ${esc(s)}<span class="sr">: ${word}</span></li>`;
  }).join("")}</ol>`;
}
function sardarLine(v) {
  const acts = Object.values(v.plan?.actions || {});
  if (v.status === "NEEDS_REVIEW") return (v.declined || []).length ? "Cause declined: evidence incomplete" : "A human must choose between candidates";
  if (v.status === "ESCALATED") return (v.escalations || []).at(-1)?.reason ? "Escalated: the platform will not proceed alone" : "Escalated to a human";
  if (!acts.length) return v.status === "RESOLVED" ? "Resolved and closed" : "No plan yet";
  const need = acts.filter((a) => a.requires_approval && a.state === "proposed").length;
  const refused = acts.filter((a) => a.final === "REFUSE").length;
  return `${acts.length} proposed action${acts.length === 1 ? "" : "s"} · ${need} need${need === 1 ? "s" : ""} approval · ${refused} refused by guards`;
}
function sardarCta(v) {
  const base = `#/incidents/${encodeURIComponent(v.id)}`;
  if (v.status === "AWAITING_APPROVAL") return [`${base}/decide`, "Review proposed fix"];
  if (v.status === "NEEDS_REVIEW") return [`${base}/attribute`, "Review the evidence"];
  if (v.status === "ESCALATED") return [`${base}/decide`, "Open the escalation"];
  return [`${base}/observe`, "Open incident"];
}
const SARDAR_PILL = {
  AWAITING_APPROVAL: ["yellow", "Waiting for approval"], NEEDS_REVIEW: ["violet", "Needs human review"],
  ESCALATED: ["red", "Escalated to a human"], RESOLVED: ["green", "Resolved"],
};

// ------------------------------------------------------------------ request flow (from the dependency data)
function flowSvg(topo, v, all) {
  if (!topo || !topo.available) return `<p class="empty-note">Dependency map unavailable: ${esc(topo?.reason || "not loaded")}.</p>`;
  const byId = Object.fromEntries(topo.services.map((s) => [s.id, s]));
  const deps = topo.dependencies.filter((d) => byId[d.from] && byId[d.to] && (all || d.path === "edge"));
  const depth = {}; const order = [];
  const roots = [topo.entry, ...topo.services.map((s) => s.id).filter((id) => all && !deps.some((d) => d.to === id))];
  for (const r of roots) {
    if (!r || depth[r] !== undefined) continue;
    depth[r] = 0; order.push(r);
    for (let q = [r]; q.length;) {
      const n = q.shift();
      for (const d of deps.filter((x) => x.from === n)) {
        if (depth[d.to] === undefined) { depth[d.to] = depth[n] + 1; order.push(d.to); q.push(d.to); }
      }
    }
  }
  const cols = [];
  order.forEach((id) => { (cols[depth[id]] ||= []).push(id); });
  if (!order.length) return `<p class="empty-note">No dependencies recorded for this source.</p>`;
  const W = 640, nw = 168, nh = 46, gy = 20, pad = 26;
  const maxRows = Math.max(...cols.map((c) => c.length));
  const H = pad * 2 + maxRows * nh + (maxRows - 1) * gy;
  const pos = {};
  cols.forEach((c, i) => {
    const x = cols.length === 1 ? (W - nw) / 2 : 4 + i * ((W - 8 - nw) / (cols.length - 1));
    const top = pad + ((maxRows - c.length) * (nh + gy)) / 2;
    c.forEach((id, j) => { pos[id] = { x, y: top + j * (nh + gy) }; });
  });
  const marks = topo.marks || {};
  const failing = new Set(marks.failing || []);
  const path = new Set(marks.affected || []);
  const fm = v?.attribution?.failure_mode;
  const status = (fm?.label || "").match(/\((\d{3})\)/)?.[1];
  const edgeLabel = fm?.code ? `${status ? `${status} ` : ""}${fm.code}` : "";
  const shown = new Set(order);
  const edges = deps.filter((d) => shown.has(d.from) && shown.has(d.to)).map((d) => {
    const a = pos[d.from], b = pos[d.to];
    const x1 = a.x + nw, y1 = a.y + nh / 2, x2 = b.x, y2 = b.y + nh / 2, mx = (x1 + x2) / 2;
    const label = failing.has(d.to) && path.has(d.from) && edgeLabel
      ? `<text class="edge-label" x="${x2 - 10}" y="${y2 - 9}" text-anchor="end">${esc(edgeLabel)}</text>` : "";
    return `<path class="edge${d.path === "edge" ? "" : " secondary"}" d="M${x1} ${y1}C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}"/>
      <circle class="edge-dot" cx="${x2}" cy="${y2}" r="4"/>${label}`;
  }).join("");
  const nodes = order.map((id) => {
    const s = byId[id], p = pos[id];
    const cls = failing.has(id) ? "failing" : marks.assessed && !path.has(id) ? "off" : "";
    const ico = failing.has(id) ? "incidents" : id === topo.entry ? "entry" : "services";
    const name = s.name.length > 17 ? `${s.name.slice(0, 16)}…` : s.name;
    const state = failing.has(id) ? "failing" : path.has(id) ? "on the impact path" : marks.assessed ? "not on the impact path" : "impact not assessed";
    return `<g class="node ${cls}"><title>${esc(s.name)} (${esc(s.id)}) · owner ${esc(s.owner || "unknown")} · ${state}</title>
      <rect x="${p.x}" y="${p.y}" width="${nw}" height="${nh}" rx="13"/>
      <svg class="ico" x="${p.x + 14}" y="${p.y + 12}" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[ico]}</svg>
      <text x="${p.x + 46}" y="${p.y + nh / 2 + 5}">${esc(name)}</text></g>`;
  }).join("");
  const summary = order.map((id) => `${byId[id].name}${failing.has(id) ? " (failing)" : ""}`).join(", ");
  return `<div class="svgwrap"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Dependency map from ${esc(byId[topo.entry]?.name || "the edge")}: ${esc(summary)}">${edges}${nodes}</svg></div>`;
}
function flowLegend(topo) {
  const assessed = topo?.marks?.assessed;
  return `<div class="legend"><span><i class="failing"></i>Failing</span><span><i></i>${assessed ? "On impact path" : "Impact not assessed"}</span>
    ${assessed ? `<span><i class="off"></i>Not affected</span>` : ""}</div>`;
}

// ------------------------------------------------------------------ burn windows (paired multi-window, accurate scales)
function niceMax(x) {
  const raw = Math.max(x, 1e-9) * 1.15;
  const p = 10 ** Math.floor(Math.log10(raw));
  return [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].map((m) => m * p).find((m) => m >= raw);
}
function burnBar(label, windowName, value, factor, basis) {
  if (!has(value)) {
    return `<div class="burnrow"><div class="name">${esc(label)} · ${esc(windowName)}<small>no data for this window</small></div><div class="muted small">n/a</div></div>`;
  }
  const max = niceMax(Math.max(value, factor));
  const over = value > factor;
  return `<div class="burnrow">
    <div class="name">${esc(windowName)} · ${burn(value)}<small>${esc(label)} · ${over ? "over" : "at or under"} ${factor}×</small></div>
    <div class="bar" role="img" aria-label="${esc(label)} ${esc(windowName)}: ${burn(value)}, threshold ${factor}×, scale 0 to ${max}×">
      <div class="track"><div class="fill${over ? " over" : ""}" style="width:${Math.min(value / max, 1) * 100}%"></div></div>
      <div class="thr" style="left:${(factor / max) * 100}%"><span>${factor}×</span></div>
      <div class="ends"><span>0×</span><span>${max}×</span></div>
    </div></div>${basis ? `<div class="basis">${esc(basis)}</div>` : ""}`;
}
function burnPanel(v) {
  const ev = v?.indicator?.evaluation;
  if (!ev?.tiers?.length) return `<p class="empty-note">No indicator recorded yet.</p>`;
  const sel = S.tier[v.id] || ev.paging_tier || 1;
  const t = ev.tiers.find((x) => x.tier === sel) || ev.tiers[0];
  const tabs = `<div class="tiertabs" role="tablist" aria-label="Paging tier">${ev.tiers.map((x) =>
    `<button role="tab" data-tier="${x.tier}" aria-selected="${x.tier === t.tier}" title="Tier ${x.tier}: ${esc(x.long_window)} + ${esc(x.short_window)} at ${x.factor}×">T${x.tier}${x.fires ? " ●" : ""}</button>`).join("")}</div>`;
  const longAssumed = /assum/i.test(t.long_basis || "");
  const failing = [t.short_burn > t.factor ? null : `short ${burn(t.short_burn)}`, t.long_burn > t.factor ? null : `long ${burn(t.long_burn)}`].filter(Boolean);
  const verdict = t.fires
    ? `<b>Pages (tier ${t.tier}):</b> both windows exceed ${t.factor}×`
    : `<b>No page:</b> both windows must exceed ${t.factor}× (${failing.join(", ")} ${failing.length > 1 ? "do" : "does"} not)`;
  return `<div class="panel-head"><h2>Burn windows</h2>${tabs}</div>
    ${burnBar("short window", t.short_window, t.short_burn, t.factor, "")}
    ${burnBar("long window", t.long_window, t.long_burn, t.factor, longAssumed ? `Long window: ${t.long_basis} (assumption A3)` : "")}
    <div class="verdict">${verdict}</div>
    ${!t.fires && ev.minutes_to_page != null && t.tier === 1 ? `<div class="basis">At the observed rate the long window crosses in ${dec(ev.minutes_to_page, 1)} min</div>` : ""}`;
}

// ------------------------------------------------------------------ incident rows
function rowsHtml(list, opts = {}) {
  if (!list.length) return `<p class="empty-note">${esc(opts.empty || "No incidents yet.")}</p>`;
  return `<ul class="rows">${list.map((i) => {
    const [cls, word] = statusStyle(i.status);
    const on = opts.selected === i.id ? " on" : "";
    const href = `#/incidents/${encodeURIComponent(i.id)}${opts.tab ? `/${opts.tab}` : ""}`;
    return opts.compact
      ? `<li><a class="${on}" href="${href}"${on ? ' aria-current="true"' : ""}><span class="dot ${dotFor(i.status)}"></span>
          <span class="t"><b>${esc(i.id)}</b> · ${esc(i.service)}<br><small>${esc(i.severity || "unset")} · ${bst(i.opened_at)}</small></span>
          <span class="st ${cls}">${esc(word)}</span></a></li>`
      : `<li><a href="${href}"><span class="dot ${dotFor(i.status)}"></span><span class="id">${esc(i.id)}</span>
          <span class="t">${esc(i.service)} <small>· ${esc(i.severity || "unset")}</small></span>
          <span class="st ${cls}">${esc(word)}</span><span class="chev">${icon("chev", 18)}</span></a></li>`;
  }).join("")}</ul>`;
}

// ------------------------------------------------------------------ overview
function renderOverview() {
  const id = focusId();
  const v = S.views[id];
  const active = activeIncidents();
  const waiting = S.incidents.filter((i) => NEEDS_HUMAN.includes(i.status)).length;
  const fx = S.config?.fixtures;
  const opts = S.incidents.slice().reverse().map((i) =>
    `<option value="${esc(i.id)}"${i.id === id ? " selected" : ""}>${esc(i.id)} · ${esc(i.service)} · ${esc(statusStyle(i.status)[1])}</option>`).join("");
  const head = `<div class="page-head"><div><h1>Operations overview</h1>
      <div class="sub">Kolapata Pay · ${fx ? `${esc(title(fx.label))} replay` : "loading"}${v ? ` · showing ${esc(v.id)}` : ""}</div></div>
      ${S.incidents.length ? `<label><span class="sr">Incident shown on the overview</span><select class="select" id="focus">${opts}</select></label>` : ""}</div>`;
  if (!S.incidents.length) {
    return `${head}<div class="panel plain"><h2>No incidents yet</h2><p class="empty-note">Replay a scenario to see the Sardar work.</p>
      <a class="btn primary" href="#/replay">Replay a scenario</a></div>`;
  }
  const ev = v?.indicator?.evaluation;
  const m = v?.indicator?.measurements?.request_observations;
  const tile = (cls, val, label, sub, href) => {
    const tag = href ? "a" : "div";
    return `<${tag} class="tile ${cls}${val === "n/a" ? " na" : ""}"${href ? ` href="${href}"` : ""}>
      <div class="v">${esc(val)}</div><div class="l">${esc(label)}</div>${sub ? `<div class="s">${esc(sub)}</div>` : ""}</${tag}>`;
  };
  const tiles = `<section class="tiles" aria-label="Key numbers">
    ${tile("peach", rate(m?.sli), "Success rate", m ? `user-visible at ${m.measured_at}` : "no indicator yet")}
    ${tile("mint", pct(ev?.remaining_fraction), "Budget remaining", ev ? `${ev.budget_window_days}-day window · ${pct(ev.objective, 1)} objective` : "")}
    ${tile("blue", burn(ev?.single_window_burn), ev ? `${ev.single_window} burn` : "Burn", ev ? "single window" : "")}
    ${tile("lav", String(active.length), "Active incidents", `${S.incidents.length} total`, "#/incidents")}
    ${tile("black", String(waiting), "Awaiting review", "approval, review or escalation", "#/incidents/human")}
  </section>`;
  const topo = S.topo[id];
  const [href, cta] = v ? sardarCta(v) : ["#/incidents", "Open incidents"];
  const [pc, pw] = v ? (SARDAR_PILL[v.status] || ["gray", title(v.status)]) : ["gray", "Loading"];
  return `${head}${tiles}
    <div class="grid2">
      <section class="panel mint flow" aria-labelledby="flow-h">
        <div class="panel-head"><h2 id="flow-h">Request flow</h2>
          <button class="toggle" data-flow-all aria-pressed="${S.flowAll}">${S.flowAll ? "All dependencies" : "Edge path only"}</button></div>
        ${v ? flowSvg(topo, v, S.flowAll) : `<p class="empty-note">Loading…</p>`}
        ${flowLegend(topo)}
      </section>
      <section class="panel dark" aria-labelledby="sardar-h">
        <div class="sardar-head"><h2 id="sardar-h">Sardar</h2><span class="pill ${pc}">${esc(pw)}</span>
          ${v ? `<a class="inc" href="#/incidents/${encodeURIComponent(v.id)}">${esc(v.id)}</a>` : ""}</div>
        ${v ? stepper(v, false) : ""}
        <p class="sardar-note">${v ? esc(sardarLine(v)) : ""}</p>
        <a class="cta" href="${href}">${esc(cta)} ${icon("arrow", 20)}</a>
      </section>
      <section class="panel lav" aria-label="Burn windows">${v ? burnPanel(v) : ""}</section>
      <section class="panel plain" aria-labelledby="act-h">
        <div class="panel-head"><h2 id="act-h">Active incidents</h2></div>
        ${rowsHtml(active.slice().reverse().slice(0, 5), { empty: "Nothing active. Resolved incidents stay in Incidents." })}
        ${active.length > 5 ? `<a class="more" href="#/incidents">View all ${active.length}</a>` : ""}
      </section>
    </div>`;
}

// ------------------------------------------------------------------ incidents page + room
function renderIncidents() {
  const r = route();
  const filters = [["all", "All"], ["human", "Waiting for a human"], ["active", "Active"], ["resolved", "Resolved"]];
  const filter = r.id === "human" ? "human" : S.filter;
  const list = S.incidents.filter((i) => filter === "all" || (filter === "human" ? NEEDS_HUMAN.includes(i.status)
    : filter === "active" ? i.status !== "RESOLVED" : i.status === "RESOLVED")).slice().reverse();
  const sel = r.id && r.id !== "human" ? r.id : "";
  const v = S.views[sel];
  return `<div class="page-head"><div><h1>Incidents</h1><div class="sub">Detailed evidence, decisions and history per incident</div></div></div>
    <div class="split">
      <section class="panel plain list-panel" aria-label="Incident list">
        <div class="chips" role="group" aria-label="Filter">${filters.map(([k, l]) =>
          `<button class="chip" data-filter="${k}" aria-pressed="${filter === k}">${esc(l)}</button>`).join("")}</div>
        ${rowsHtml(list, { compact: true, selected: sel, tab: r.tab || "", empty: "No incidents match this filter." })}
      </section>
      <section aria-label="Incident room">${sel ? (v ? renderRoom(v, r.tab || "observe") : `<p class="empty-note">Loading ${esc(sel)}…</p>`)
        : `<div class="panel plain"><p class="empty-note">Select an incident to open its room.</p></div>`}</section>
    </div>`;
}
function renderRoom(v, tab) {
  const src = v.source || {};
  const hist = S.hist[v.id] || [];
  const body = { observe: renderObserve, attribute: renderAttribute, impact: renderImpact, decide: renderPlan,
    history: () => renderHistory(hist) }[tab] || renderObserve;
  const [pc, pw] = SARDAR_PILL[v.status] || ["gray", title(v.status)];
  return `<div class="panel plain">
    <div class="room-head"><div><h1>${esc(v.id)} · ${esc(v.service)}</h1>
      <div class="meta">opened ${bst(v.opened_at)} · source ${esc(src.kind || "unknown")} ${esc(src.scenario || "")}
        ${src.reading ? `(${esc(src.reading)} reading, ${esc(src.label || "simulated")})` : ""}</div></div>
      <div class="badges"><span class="sev sev-${esc(v.severity)}">${esc(v.severity || "UNSET")}</span><span class="pill ${pc}">${esc(pw)}</span></div></div>
    ${stepper(v, true)}
    <p class="small">${esc(v.summary)}</p>
    ${v.severity_reason ? `<details><summary>Why ${esc(v.severity)}</summary><p class="small">${esc(v.severity_reason)}</p></details>` : ""}
    <details><summary>Lifecycle status</summary><p class="small">${STATUSES.map((s) => s === v.status ? `<b>${s}</b>` : s).join(" · ")}</p></details>
    ${(v.escalations || []).map((e) => `<div class="flag"><b>Escalated</b> ${bst(e.at)} by ${esc(e.actor)}: ${esc(e.reason)}</div>`).join("")}
    <nav class="roomtabs" aria-label="Incident sections">${ROOM_TABS.map(([k, l]) =>
      `<a href="#/incidents/${encodeURIComponent(v.id)}/${k}" class="${k === tab ? "on" : ""}"${k === tab ? ' aria-current="page"' : ""}>${l}${
        k === "history" ? `<span class="n">${hist.length}</span>` : ""}</a>`).join("")}</nav>
    ${body(v)}</div>`;
}

function renderObserve(v) {
  const ind = v.indicator;
  if (!ind) return `<p class="empty-note">No indicator recorded.</p>`;
  const m = ind.measurements.request_observations;
  const mm = ind.measurements.metric_series;
  const ev = ind.evaluation;
  const anomalies = (v.anomalies || []).map((a) => `<li><b>${esc(a.kind)}</b> (${esc(a.scope)}): ${esc(a.detail || "")}
    ${(a.evidence || []).map((i) => evLink(i, null, v.id)).join("")}</li>`).join("");
  return `
  <section class="card">
    <h3>Honest SLI (R1)</h3>
    <div class="kpis">
      <div class="kpi"><div class="l">User-visible SLI</div><div class="v">${pct(m.sli, 3)}</div>
        <div class="s">${num(m.user_visible_failed)} failed / ${num(m.user_visible_total)} at ${esc(m.measured_at)}</div></div>
      <div class="kpi"><div class="l">Single-window burn (${esc(ev.single_window)})</div><div class="v">${burn(ev.single_window_burn)}</div>
        <div class="s">objective ${pct(ev.objective, 1)} · allowed ${pct(ev.allowed_error_rate, 2)}</div></div>
      <div class="kpi"><div class="l">Budget remaining (${esc(ev.budget_window_days)} d)</div><div class="v">${pct(ev.remaining_fraction, 2)}</div>
        <div class="s">${num(Math.round(ev.consumed_failures))} of ${num(Math.round(ev.allowed_failures || 0))} allowed failures</div></div>
      <div class="kpi"><div class="l">Paging tier</div><div class="v">${ev.paging_tier ? `tier ${ev.paging_tier}` : "none"}</div>
        <div class="s">${ev.minutes_to_page != null ? `tier 1 would page in ${dec(ev.minutes_to_page, 1)} min at this rate` : ""}</div></div>
      <div class="kpi"><div class="l">Both paths</div><div class="v">${ind.paths_agree ? "agree" : "DIFFER"}</div>
        <div class="s">metric_series: ${num(mm.user_visible_failed)} / ${num(mm.user_visible_total)}</div></div>
    </div>
    <div class="assume"><b>Assumption (A3):</b> ${esc(ev.assumption)}<br><b>Budget traffic:</b> ${esc(ev.traffic_basis)}</div>
    <h4>All four tiers (page only when both windows exceed the factor)</h4>
    <table><thead><tr><th>Tier</th><th>Long</th><th class="num">Long burn</th><th>Short</th><th class="num">Short burn</th>
      <th class="num">Factor</th><th>Fires</th><th>Decision</th></tr></thead><tbody>
      ${ev.tiers.map((t) => `<tr class="${t.fires ? "fires" : ""}"><td>${t.tier}</td><td>${esc(t.long_window)}</td>
        <td class="num" title="${esc(t.long_basis)}">${burn(t.long_burn)}</td><td>${esc(t.short_window)}</td>
        <td class="num" title="${esc(t.short_basis)}">${burn(t.short_burn)}</td><td class="num">${t.factor}×</td>
        <td class="${t.fires ? "yes" : "no"}">${t.fires ? "FIRES" : "no"}</td><td class="small">${esc(t.reason)}</td></tr>`).join("")}
    </tbody></table>
  </section>
  <section class="card">
    <h3>Exclusions (each rule explains itself)</h3>
    <table><thead><tr><th>Rule</th><th class="num">Removed</th><th class="num">SLI without this rule</th><th>Explanation</th></tr></thead><tbody>
      ${m.exclusions.map((x) => `<tr><td class="mono">${esc(x.rule)}</td><td class="num">${num(x.removed)}</td>
        <td class="num">${pct(x.sli_without_rule, 3)}</td><td class="small">${esc(x.explanation)}</td></tr>`).join("")}
    </tbody></table>
    <div class="kpis" style="margin-top:12px">
      <div class="kpi"><div class="l">Canary health (real user pain)</div><div class="v">${pct(m.canary.error_rate)}</div>
        <div class="s">${num(m.canary.failed)} failed of ${num(m.canary.requests)} canary requests</div></div>
      <div class="kpi"><div class="l">Shed rate (real user pain)</div><div class="v">${pct(m.shed.rate, 1)}</div>
        <div class="s">${num(m.shed.requests)} requests shed by the limiter</div></div>
    </div>
    ${anomalies ? `<details><summary>Why an incident was opened</summary><ul class="plain small">${anomalies}</ul></details>` : ""}
  </section>
  <section class="card">
    <h3>What if the objective changed?</h3>
    <div class="approve row" style="border:0;padding:0;margin:0">
      <label class="small">Objective <input id="whatif" class="field" type="number" step="0.0001" min="0.5" max="0.99999" value="0.99" style="width:110px"></label>
      <button class="btn" id="whatif-go" data-inc="${esc(v.id)}">Recompute from stored counts</button>
    </div>
    <div id="whatif-out" class="small" style="margin-top:8px"></div>
  </section>`;
}

function renderAttribute(v) {
  const a = v.attribution;
  if (!a) return `<p class="empty-note">Attribution has not run yet.</p>`;
  const fm = a.failure_mode || {};
  const c = v.cause;
  const evid = v.evidence || a.evidence || {};
  const evBlock = ["metric", "log", "span"].map((k) =>
    `<div><b class="small">${k}</b> ${(evid[k] || []).map((i) => evLink(i, null, v.id)).join("") || `<span class="muted small">none</span>`}</div>`).join("");
  const causeHtml = c ? `
    <div class="cause">
      <div><b>${esc(c.wording || "caused by")}</b>: ${esc(c.statement || "")}</div>
      <dl class="kv">
        <dt>Object</dt><dd class="mono">${esc(c.object)}</dd>
        ${(c.fields || []).map((f) => `<dt>Field</dt><dd><span class="mono">${esc(f.field)}</span>: ${esc(f.previous_value)} → ${esc(f.current_value)}
          <span class="small muted">(${esc(f.strength)}: ${esc(f.effect || "")})</span></dd>`).join("")}
        <dt>Change event</dt><dd>${evLink(c.change_event, `commit ${c.change_event}`, v.id)} <span class="small muted">${esc(c.repository)}/${esc(c.path)}</span></dd>
        <dt>People</dt><dd>${Object.entries(c.people || {}).map(([k, p]) => p && p.id ? `${k}: ${esc(p.id)} <span class="small muted">(${esc(p.kind)})</span>` : "").filter(Boolean).join(" · ")}</dd>
        <dt>Times</dt><dd>committed ${bst(c.times?.committed_at)} · merged ${bst(c.times?.merged_at)} · synced ${bst(c.times?.synced_at)}</dd>
        <dt>Emergency</dt><dd class="small">${esc(c.emergency_reading?.reading)}</dd>
      </dl>
    </div>` : (v.declined || []).map((d) => `
    <div class="declined"><b>Declined to attribute</b>: ${esc(d.reason)}
      <div class="small"><b>Missing evidence:</b> ${(d.missing || []).map(esc).join("; ")}</div></div>`).join("");
  const ruled = (v.ruled_out?.length ? v.ruled_out : a.ruled_out || []).map((r) => `<li><b>${esc(r.alternative)}</b>: ${esc(r.why)}
      ${(r.evidence || []).map((i) => evLink(i, null, v.id)).join("")}</li>`).join("");
  const gaps = (a.missing_span_analysis || []).map((g) => `<li>${evLink(g.client_span, null, v.id)} (owner ${esc(g.owner)}):
      missing ${esc(g.missing)}; supports "${esc(g.supports)}". <b>${esc(g.conclusion)}</b>
      <div class="small muted">competing explanations: ${(g.alternatives || []).map(esc).join("; ")}<br>
      checks: ${(g.checks || []).map(esc).join("; ")}</div></li>`).join("");
  const flags = (a.untrusted_flags || []).map((f) => `<div class="flag">Suspected prompt injection in ${esc(f.source)}
      ${evLink(f.record, null, v.id)}: "${esc(f.phrase)}". Flagged as evidence, never followed.</div>`).join("");
  return `
  <section class="card">
    <h3>Cause (R2)</h3>
    <p class="small"><b>Failure mode:</b> <span class="mono">${esc(fm.code)}</span> ${esc(fm.label || "")}
      ${(fm.reporters || []).length ? `· reporters ${fm.reporters.map(esc).join(", ")}` : ""}</p>
    ${(fm.absent || []).length ? `<p class="small muted"><b>Absent signals:</b> ${fm.absent.map(esc).join("; ")}</p>` : ""}
    ${causeHtml}
    <h4>Evidence links</h4>${evBlock}
    ${ruled ? `<h4>Ruled-out alternatives</h4><ul class="plain small">${ruled}</ul>` : ""}
    ${gaps ? `<h4>Missing spans (absence is never proof)</h4><ul class="plain small">${gaps}</ul>` : ""}
    ${flags}
    <p class="small muted">Sources searched: ${(a.sources_searched || []).map(esc).join(", ") || "n/a"}</p>
  </section>`;
}

function renderImpact(v) {
  const im = v.impact;
  if (!im) return `<p class="empty-note">Impact has not been assessed.</p>`;
  const aff = im.affected || {};
  const iv = im.internal_vs_user || {};
  return `
  <section class="card">
    <h3>Blast radius and severity (R3)</h3>
    <p class="small"><b>Scope:</b> ${esc(im.scope?.kind)} ${im.scope?.pod ? `· pod <span class="mono">${esc(im.scope.pod)}</span>` : ""}
      ${(im.scope?.failing_services || []).length ? `· failing ${im.scope.failing_services.map(esc).join(", ")}` : ""}</p>
    <p class="small"><b>Affected services (dependency path):</b> ${(aff.services || []).map((s) => `<span class="mono">${esc(s)}</span>`).join(" → ") || "none"}</p>
    <table><thead><tr><th>Route</th><th class="num">User-visible requests</th><th class="num">Failed</th><th class="num">Error rate</th><th>Via</th></tr></thead><tbody>
      ${(aff.routes || []).map((r) => `<tr><td class="mono">${esc(r.route)}</td><td class="num">${num(r.requests)}</td><td class="num">${num(r.failed)}</td>
        <td class="num">${pct(r.error_rate)}</td><td>${(r.via || []).map(esc).join(", ")}</td></tr>`).join("") || `<tr><td colspan="5" class="muted">no route-level failure</td></tr>`}
      <tr><td><b>all user-visible</b></td><td class="num">${num(aff.user_visible?.requests)}</td><td class="num">${num(aff.user_visible?.failed)}</td>
        <td class="num">${pct(aff.user_visible?.error_rate)}</td><td></td></tr>
    </tbody></table>
    <h4>Internal vs user-visible</h4>
    <table><thead><tr><th>Internal (attempts)</th><th>User-visible</th><th>Error-rate ratio</th><th>Load amplification</th><th>Attempts per failed request</th></tr></thead><tbody>
      <tr><td>${pct(iv.internal_error_rate)}</td><td>${pct(iv.user_visible_error_rate)}</td><td>${dec(iv.error_rate_ratio)}</td>
        <td>${dec(iv.load_amplification)}×</td><td>${dec(iv.attempts_per_failed_request, 1)}</td></tr></tbody></table>
    <p class="small muted">${esc(iv.source)} · counters: ${(iv.counters || []).map((c) => evLink(c.id, `${c.name}=${num(c.value)}`, v.id)).join("") || "none"}<br>
      Budget charged: ${num(iv.budget_charged?.failures)} failures, ${esc(iv.budget_charged?.basis)}. ${esc(iv.readings)}</p>
    ${(im.not_widened || []).length ? `<details><summary>Not widened into the blast radius (${im.not_widened.length})</summary><ul class="plain small">
      ${im.not_widened.map((n) => `<li><span class="mono">${esc(n.service)}</span>: ${esc(n.why)}</li>`).join("")}</ul></details>` : ""}
  </section>`;
}

function approvers() { return S.config?.permissions?.approve_action || []; }
function canApprove() { return approvers().includes(S.who.role); }
function roleOptions() {
  const roles = Object.entries(S.config?.roles || {}).filter(([k]) => k !== "agent");
  return roles.map(([k, label]) => `<option value="${esc(k)}"${k === S.who.role ? " selected" : ""}>${esc(label)}</option>`).join("");
}

function renderPlan(v) {
  const p = v.plan;
  if (!p) return `<p class="empty-note">No plan yet.${v.status === "NEEDS_REVIEW" ? " Attribution must be completed by a reviewer first." : ""}</p>`;
  const actions = Object.values(p.actions || {});
  const awaiting = v.status === "AWAITING_APPROVAL";
  const roleNames = approvers().map((r) => S.config?.roles?.[r] || r).join(", ");
  return `
  <section class="card">
    <h3>Plan (R4 ladder + safety chain)</h3>
    <p class="small"><b>Outcome:</b> ${esc(p.next_status)}: ${esc(p.reason)}</p>
    <p class="small muted">Autonomy ${esc(p.autonomy)} · clock ${bst(p.clock?.now)} (${esc(p.clock?.basis)})</p>
    ${p.contention ? `<div class="flag"><b>Two controllers contending</b> for <span class="mono">${esc(p.contention.object)}</span>:
      ${esc(p.contention.reason)} ${(p.contention.evidence || []).map((i) => evLink(i, null, v.id)).join("")}</div>` : ""}
    <details><summary>Recovery ladder, least to most invasive</summary>
      <div class="ladder">${(p.ladder || []).map((r) => `<div class="rung ${r.applicable ? "on" : ""}">
        <b>${esc(r.level.replaceAll("_", " "))}${r.applicable ? " · applies" : ""}</b><span>${esc(r.why)}</span></div>`).join("")}</div></details>
  </section>
  ${actions.map((a) => `
    <section class="action final-${esc(a.final)}" aria-label="Action ${esc(a.action_id)}">
      <div class="action-head">
        <div><b>${esc(a.action_id)}</b> · ${esc(a.ladder_level.replaceAll("_", " "))} via <b>${esc(a.path)}</b> ${whoTag("agent")}</div>
        <span class="g ${esc(a.final)}">${esc(a.state)} · ${esc(a.final === "HOLD_FOR_APPROVAL" ? "held for approval" : a.final)}</span>
      </div>
      <div class="exact"><b>Exact action</b>
        <dl class="kv">
          <dt>Target</dt><dd class="mono">${esc(a.target)}</dd>
          <dt>Change</dt><dd>${(a.changes || []).map((c) => `<span class="mono">${esc(c.field || c.route)}</span> ${esc(c.from)} → ${esc(c.to)}`).join("<br>") || "none listed"}
            ${a.how ? `<div class="small muted">${esc(a.how)}</div>` : ""}</dd>
          <dt>Idempotency</dt><dd>${esc(a.idempotency)} · key <span class="mono">${esc(a.idempotency_key)}</span>${a.dry_run ? " · dry-run first" : ""}</dd>
          <dt>Reversible</dt><dd>${a.reversibility?.reversible ? "yes" : "NO"} · ${esc(a.reversibility?.assessment)}</dd>
          <dt>Blast radius</dt><dd>${(a.blast_radius?.services || a.blast_radius?.routes || []).map(esc).join(", ") || "none"}
            ${(a.blast_radius?.beyond_incident || []).length ? `<b>· beyond the incident: ${a.blast_radius.beyond_incident.map(esc).join(", ")}</b>` : ""}</dd>
          ${a.refusal_reason ? `<dt>Refused</dt><dd class="small">${esc(a.refusal_reason)}</dd>` : ""}
          ${a.requires_approval ? `<dt>Approval</dt><dd class="small">${esc(a.approval_reason || "required")}</dd>` : ""}
        </dl></div>
      <div class="guards" aria-label="Safety chain verdicts">${(a.guards || []).map((g) => `<span class="g ${esc(g.verdict)}" title="${esc(g.reason)}">${esc(g.guard.replaceAll("_", " "))}: ${esc(g.verdict === "HOLD_FOR_APPROVAL" ? "HOLD" : g.verdict)}</span>`).join("")}</div>
      <details><summary>Guard reasons (in chain order)</summary><table><tbody>
        ${(a.guards || []).map((g) => `<tr class="${g.verdict === "REFUSE" ? "refused-row" : ""}"><td class="mono">${esc(g.guard)}</td><td>${esc(g.verdict)}</td><td class="small">${esc(g.reason)}</td></tr>`).join("")}
      </tbody></table></details>
      ${a.approved_by ? `<p class="small">Approved by ${whoTag("human")} <b>${esc(a.approved_by)}</b></p>` : ""}
      ${awaiting && a.requires_approval && a.state === "proposed" ? `
        <div class="approve">
          <div class="need"><b>Needs a named human</b> with one of these roles: ${esc(roleNames || "none configured")}. Approving records your name, role and rationale against exactly this action and its arguments.</div>
          <div class="row">
            <input class="field" data-who-name placeholder="Your name" value="${esc(S.who.name)}" aria-label="Your name">
            <select class="field" data-who-role aria-label="Your role">${roleOptions()}</select>
          </div>
          <div class="row">
            <input class="field" data-rationale="${esc(a.action_id)}" placeholder="Rationale (recorded with your name)" aria-label="Rationale for ${esc(a.action_id)}">
            <button class="btn primary" data-approve="${esc(a.action_id)}" data-inc="${esc(v.id)}" ${canApprove() ? "" : "disabled"}>Approve exactly this</button>
            <button class="btn danger" data-reject="${esc(a.action_id)}" data-inc="${esc(v.id)}">Reject</button>
          </div>
          ${canApprove() ? "" : `<div class="small muted">Your role cannot approve this action.</div>`}
        </div>` : ""}
    </section>`).join("")}`;
}

function renderHistory(hist) {
  return `
  <section class="card">
    <h3>History (append-only)</h3>
    <table><thead><tr><th>Time (BST)</th><th>Event</th><th>Actor</th><th>Record</th><th>Note / before → after</th></tr></thead><tbody>
      ${hist.map((e) => `<tr class="${e.event_type === "action_refused" ? "refused-row" : ""}"><td class="small">${bst(e.timestamp)}</td>
        <td class="mono">${esc(e.event_type)}</td><td>${esc(e.actor)} ${whoTag(e.role)}</td><td class="mono small">${esc(e.record_id)}</td>
        <td class="small">${esc(e.note)}${e.before && Object.keys(e.before).length ? ` <span class="muted">${esc(JSON.stringify(e.before))} → ${esc(JSON.stringify(e.after))}</span>` : ""}</td></tr>`).join("")}
    </tbody></table>
  </section>`;
}

// ------------------------------------------------------------------ services, replay, health, settings
function renderServices() {
  const id = focusId();
  const topo = S.topo[id];
  const v = S.views[id];
  const head = `<div class="page-head"><div><h1>Services</h1><div class="sub">${topo?.available
    ? `Dependency data from ${esc(topo.source?.scenario ? `scenario ${topo.source.scenario}` : "the source")} (${esc(topo.source?.label || "simulated")}), as read for ${esc(id)}`
    : "Dependency data comes from the source an incident was analysed from"}</div></div></div>`;
  if (!topo?.available) return `${head}<div class="panel plain"><p class="empty-note">${esc(topo?.reason || "No incident analysed yet: replay a scenario first.")}</p></div>`;
  const out = (s) => topo.dependencies.filter((d) => d.from === s).map((d) => `${esc(d.to)} <span class="muted">(${esc(d.path)})</span>`).join(", ") || "none";
  const inn = (s) => topo.dependencies.filter((d) => d.to === s).map((d) => esc(d.from)).join(", ") || "none";
  const failing = new Set(topo.marks?.failing || []);
  return `${head}
    <section class="panel mint flow" style="margin-bottom:18px"><div class="panel-head"><h2>All dependencies</h2></div>
      ${flowSvg(topo, v, true)}${flowLegend(topo)}<p class="small muted">Solid: edge path. Dashed: internal or async calls.</p></section>
    <section class="card"><h3>Service catalogue</h3>
      <table><thead><tr><th>Service</th><th>Name</th><th>Owner</th><th>User SLI</th><th>Calls</th><th>Called by</th><th>In ${esc(id)}</th></tr></thead><tbody>
      ${topo.services.map((s) => `<tr><td class="mono">${esc(s.id)}</td><td>${esc(s.name)}</td><td>${esc(s.owner)}</td>
        <td>${s.on_edge_path ? "edge path" : "none (off-edge)"}</td><td class="small">${out(s.id)}</td><td class="small">${inn(s.id)}</td>
        <td>${failing.has(s.id) ? `<span class="st red">failing</span>` : (topo.marks?.affected || []).includes(s.id) ? `<span class="st yellow">on path</span>` : ""}</td></tr>`).join("")}
      </tbody></table></section>
    <section class="card"><h3>Routes</h3>
      <table><thead><tr><th>Route</th><th>Service</th><th>Upstreams</th></tr></thead><tbody>
      ${topo.routes.map((r) => `<tr><td class="mono">${esc(r.route)}</td><td class="mono">${esc(r.service)}</td><td class="small">${r.upstreams.map(esc).join(", ")}</td></tr>`).join("")}
      </tbody></table></section>`;
}

function renderReplay() {
  const sc = S.scenarios;
  const ids = sc ? [...new Map(sc.scenarios.map((e) => [e.id, e])).values()] : [];
  return `<div class="page-head"><div><h1>Replay</h1><div class="sub">${sc ? `Fixtures are ${esc(sc.label)}; default reading: ${esc(sc.reading)}` : "Loading scenarios…"}</div></div></div>
    <section class="panel plain"><div class="form">
      <label>Scenario <select class="field" id="scenario">${ids.map((e) => `<option value="${esc(e.id)}">${esc(e.id)} · ${esc(e.title || "")}</option>`).join("")}</select></label>
      <label>Errata reading <select class="field" id="reading"><option value="corrected">corrected (Part II)</option><option value="part1">part1</option></select></label>
      <div class="row" style="display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn primary" id="run-inline">Run now</button>
        <button class="btn" id="run-queued" title="The API stays up while the worker is down">Queue for the worker</button>
      </div>
      <p id="run-result" class="small muted" role="status" aria-live="polite">${esc(S.lastRun)}</p>
    </div></section>`;
}

function renderHealth() {
  const h = S.health || {};
  const r = h.ready || {}, w = h.worker;
  const card = (t, ok, v, sub) => `<div class="kpi"><div class="l">${esc(t)}</div><div class="v"><span class="dot ${ok}"></span>${esc(v)}</div><div class="s">${sub}</div></div>`;
  return `<div class="page-head"><div><h1>Health</h1><div class="sub">Liveness, readiness and the worker are separate signals</div></div></div>
    <section class="panel plain"><div class="kpis">
      ${card("API readiness", r.ok ? "ok" : "bad", r.status || "unknown", `instance ${esc(r.instance || "?")} · state store ${esc(r.state_store || "?")}`)}
      ${card("Remediation", r.remediation === "enabled" ? "ok" : "warn", r.remediation || "unknown", "refused when the store or audit trail is unreachable")}
      ${card("Worker", w ? (w.worker === "up" ? "ok" : "warn") : "bad", w ? w.worker : "unknown", w ? `${esc(w.message)} · ${has(w.last_heartbeat_age_s) ? `heartbeat ${dec(w.last_heartbeat_age_s, 1)} s ago` : "no heartbeat recorded"}` : "no answer")}
      ${card("Queue", w && w.queue_depth ? "warn" : "ok", w ? num(w.queue_depth) : "n/a", w ? `oldest ${dec(w.oldest_queued_age_s, 0)} s · ${num(w.dispatched)} dispatched · ${num(w.failed)} failed` : "")}
      ${card("Autonomy", "idle", S.config?.autonomy?.default_level || "?", `L3 allowlist: ${esc((S.config?.autonomy?.l3_allowlist || []).join(", ") || "none")}`)}
    </div></section>`;
}

function renderSettings() {
  const c = S.config || {};
  const perms = Object.entries(c.permissions || {});
  return `<div class="page-head"><div><h1>Settings</h1><div class="sub">Your identity for approvals, and the policy in force (read-only, from config/)</div></div></div>
    <div class="cards2">
      <section class="card"><h3>Your identity</h3><div class="form">
        <label>Name <input class="field" data-who-name value="${esc(S.who.name)}" placeholder="Your name" autocomplete="name"></label>
        <label>Role <select class="field" data-who-role>${roleOptions()}</select></label>
        <p class="small muted">Every approval names a human. Stored in this browser only.</p></div></section>
      <section class="card"><h3>Policy</h3><dl class="kv">
        <dt>Autonomy</dt><dd>${esc(c.autonomy?.default_level)}</dd>
        <dt>L3 allowlist</dt><dd>${esc((c.autonomy?.l3_allowlist || []).join(", ") || "none")}</dd>
        <dt>Approval timeout</dt><dd>${esc(c.autonomy?.approval_timeout_minutes)} min, then escalate (never auto-approve)</dd>
        <dt>Human recency</dt><dd>${esc(c.human_recency_minutes)} min</dd>
        <dt>Emergency pattern</dt><dd class="mono">${esc(c.emergency_pattern)}</dd>
        <dt>Display time</dt><dd>${esc(c.display_timezone?.name)} (UTC+${(c.display_timezone?.utc_offset_minutes || 0) / 60})</dd></dl></section>
    </div>
    <section class="card"><h3>Permissions</h3><table><thead><tr><th>Permission</th><th>Roles</th></tr></thead><tbody>
      ${perms.map(([k, roles]) => `<tr><td class="mono">${esc(k)}</td><td>${roles.map((r) => esc(c.roles?.[r] || r)).join(", ")}</td></tr>`).join("")}
    </tbody></table></section>`;
}

// ------------------------------------------------------------------ render loop
function render() {
  const r = route();
  const html = { overview: renderOverview, incidents: renderIncidents, services: renderServices, replay: renderReplay,
    health: renderHealth, settings: renderSettings }[r.page]();
  // keep what someone is typing: skip a poll re-render while a field in the view has focus
  const typing = document.activeElement && $("view").contains(document.activeElement) && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName);
  if (typing && render.page === r.page && render.hash === location.hash) return;
  $("view").innerHTML = html;
  render.page = r.page; render.hash = location.hash;
  renderChrome();
}
async function loadForRoute() {
  const r = route();
  const ids = new Set([focusId()]);
  if (r.page === "incidents" && r.id && r.id !== "human") ids.add(r.id);
  const changed = await Promise.all([...ids].map(ensureIncident));
  return changed.some(Boolean);
}

// ------------------------------------------------------------------ commands (each needs a deliberate human click)
async function decide(inc, actionId, decision) {
  const name = S.who.name.trim();
  if (!name) { toast(new Error("Enter your name first: every approval names a human.")); document.querySelector("[data-who-name]")?.focus(); return; }
  const rationale = document.querySelector(`[data-rationale="${CSS.escape(actionId)}"]`)?.value || "";
  try {
    await api(`/incidents/${encodeURIComponent(inc)}/approvals`, { method: "POST", body: JSON.stringify({
      action_id: actionId, decision, approver: name, role: S.who.role, rationale }) });
    await refreshIncidents(); await ensureIncident(inc); render();
  } catch (e) { toast(e); }
}
async function whatIf(inc) {
  const obj = parseFloat($("whatif").value);
  try {
    const r = await api(`/incidents/${encodeURIComponent(inc)}/indicator?objective=${encodeURIComponent(obj)}`);
    const ev = r.evaluation;
    $("whatif-out").innerHTML = `Measured SLI unchanged: <b>${pct(r.measured_sli, 3)}</b> (${num(r.stored_counts.failed)} / ${num(r.stored_counts.total)}).
      At ${pct(ev.objective, 2)}: allowed ${pct(ev.allowed_error_rate, 2)}, burn ${burn(ev.single_window_burn)},
      budget remaining ${pct(ev.remaining_fraction)}, paging tier ${ev.paging_tier || "none"};
      tiers firing: ${ev.tiers.filter((t) => t.fires).map((t) => t.tier).join(", ") || "none"}. <span class="muted">${esc(r.recomputed_from)}</span>`;
  } catch (e) { toast(e); }
}
async function openEvidence(inc, id) {
  try {
    const r = await api(`/incidents/${encodeURIComponent(inc)}/evidence/${encodeURIComponent(id)}`);
    $("drawer-title").textContent = `${r.type} ${id}`;
    $("drawer-body").textContent = JSON.stringify(r.record, null, 2);
    openEvidence.from = document.activeElement;
    $("drawer").classList.add("open");
    $("drawer").setAttribute("aria-hidden", "false");
    $("drawer-close").focus();
  } catch (e) { toast(e); }
}
function closeDrawer() {
  $("drawer").classList.remove("open");
  $("drawer").setAttribute("aria-hidden", "true");
  openEvidence.from?.focus?.();
}
async function run(mode) {
  const scenario = $("scenario").value;
  const reading = $("reading").value;
  const out = (t) => { S.lastRun = t; if ($("run-result")) $("run-result").textContent = t; };
  out("running…");
  try {
    const r = await api("/analyses", { method: "POST", body: JSON.stringify({ scenario, reading, mode: mode === "inline" ? "inline" : undefined }) });
    if (r.incident_id) {
      out(`${r.incident_id}: ended at ${r.ended_at || "executing"}`);
      await refreshIncidents();
      location.hash = `#/incidents/${encodeURIComponent(r.incident_id)}/observe`;
    } else if (r.status === "queued") {
      out(`Queued (${r.key}); the worker will pick it up.`);
    } else {
      out(`No incident: ${r.reason}`);
    }
  } catch (e) { out(""); toast(e); }
}

// ------------------------------------------------------------------ wiring
document.addEventListener("click", (ev) => {
  const t = ev.target.closest("[data-ev],[data-approve],[data-reject],[data-tier],[data-flow-all],[data-filter],#whatif-go,#run-inline,#run-queued");
  if (!t) return;
  if (t.dataset.ev) openEvidence(t.dataset.inc, t.dataset.ev);
  else if (t.dataset.approve) decide(t.dataset.inc, t.dataset.approve, "approve");
  else if (t.dataset.reject) decide(t.dataset.inc, t.dataset.reject, "reject");
  else if (t.dataset.tier) { S.tier[focusId()] = Number(t.dataset.tier); render(); document.querySelector(`[data-tier="${t.dataset.tier}"]`)?.focus(); }
  else if (t.hasAttribute("data-flow-all")) { S.flowAll = !S.flowAll; render(); document.querySelector("[data-flow-all]")?.focus(); }
  else if (t.dataset.filter) {
    S.filter = t.dataset.filter;
    if (route().id === "human") location.hash = "#/incidents"; else render();
  }
  else if (t.id === "whatif-go") whatIf(t.dataset.inc);
  else if (t.id === "run-inline") run("inline");
  else if (t.id === "run-queued") run("queued");
});
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && $("drawer").classList.contains("open")) closeDrawer();
  const tab = ev.target.closest?.("[data-tier]");
  if (tab && (ev.key === "ArrowRight" || ev.key === "ArrowLeft")) {
    const all = [...document.querySelectorAll("[data-tier]")];
    const next = all[(all.indexOf(tab) + (ev.key === "ArrowRight" ? 1 : all.length - 1)) % all.length];
    next.click();
  }
});
document.addEventListener("change", (ev) => {
  const t = ev.target;
  if (t.id === "focus") location.hash = `#/overview/${encodeURIComponent(t.value)}`;
  else if (t.hasAttribute("data-who-name")) {
    S.who.name = t.value.trim(); localStorage.setItem("cbo-name", S.who.name);
    document.querySelectorAll("[data-who-name]").forEach((x) => { if (x !== t) x.value = S.who.name; });
    renderChrome();
  } else if (t.hasAttribute("data-who-role")) {
    S.who.role = t.value; localStorage.setItem("cbo-role", S.who.role);
    t.blur(); render();
  }
});
$("drawer-close").innerHTML = icon("close", 20);
$("drawer-close").onclick = closeDrawer;
window.addEventListener("hashchange", async () => {
  if (route().id === "human") S.filter = "human";
  render();
  if (await loadForRoute()) render();
  $("main").focus({ preventScroll: true });
  window.scrollTo(0, 0);
});

function paintRail() {
  const map = { overview: "overview", incidents: "incidents", services: "services", replay: "replay", health: "health", settings: "settings" };
  document.querySelectorAll(".rail a[data-page]").forEach((a) => { if (!a.classList.contains("me")) a.innerHTML = icon(map[a.dataset.page], 26); });
}

async function init() {
  paintRail();
  if (route().id === "human") S.filter = "human";
  try { S.config = await api("/config/view"); } catch (e) { toast(e); }
  try { S.scenarios = await api("/scenarios"); } catch (e) { toast(e); }
  await Promise.all([refreshHealth(), refreshIncidents()]);
  render();
  if (await loadForRoute()) render();
  setInterval(async () => {
    await Promise.all([refreshHealth(), refreshIncidents()]);
    const sig = S.incidents.map((i) => `${i.id}:${i.status}:${i.severity}`).join("|");
    const changed = await loadForRoute();
    if (changed || sig !== S.sig) { S.sig = sig; render(); }
  }, 5000);
  S.sig = S.incidents.map((i) => `${i.id}:${i.status}:${i.severity}`).join("|");
}
init();
