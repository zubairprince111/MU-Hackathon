/* Cha-Bagan Ops AI operator UI. Plain JS, no build step. Every number shown here
   comes from the API's projections; the UI decides nothing. Times: stored UTC,
   displayed in Bangladesh Standard Time (UTC+6). */
"use strict";

const STATUSES = ["DETECTED", "ATTRIBUTING", "ATTRIBUTED", "NEEDS_REVIEW", "PLANNING", "AWAITING_APPROVAL",
  "EXECUTING", "VERIFYING", "RESOLVED", "ESCALATED"];
const S = { incidents: [], selected: null, view: null, history: [], config: null, scenarios: [] };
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
const pct = (x, d = 2) => (x === null || x === undefined ? "n/a" : `${(x * 100).toFixed(d)}%`);
const burn = (x) => (x === null || x === undefined ? "n/a" : `${Number(x).toFixed(1)}×`);
const num = (x) => (x === null || x === undefined ? "n/a" : Number(x).toLocaleString("en-US"));
const dec = (x, d = 2) => (x === null || x === undefined ? "n/a" : Number(x).toFixed(d));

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
function evLink(id, label) {
  return `<span class="ev" data-ev="${esc(id)}" title="Open the record">${esc(label || id)}</span>`;
}
function whoTag(role) {
  if (role === "agent") return `<span class="who-tag who-agent">Sardar (AI) proposed</span>`;
  if (role === "system") return `<span class="who-tag who-system">platform</span>`;
  return `<span class="who-tag who-human">human${role && role !== "human" ? ` · ${esc(role)}` : ""}</span>`;
}

// ------------------------------------------------------------------ health + lists
async function refreshHealth() {
  const out = [];
  try {
    const r = await fetch("/health/ready");
    const b = await r.json();
    out.push(`<span class="pill ${r.ok ? "ok" : "bad"}">API ${esc(b.instance)}: ${esc(b.status)}</span>`);
    out.push(`<span class="pill ${r.ok ? "ok" : "bad"}">remediation ${esc(b.remediation)}</span>`);
  } catch (_) { out.push(`<span class="pill bad">API unreachable</span>`); }
  try {
    const w = await api("/health/worker");
    const cls = w.worker === "up" ? "ok" : "warn";
    out.push(`<span class="pill ${cls}">${esc(w.message)}</span>`);
    out.push(`<span class="pill">queue ${num(w.queue_depth)}${w.oldest_age_s != null ? `, oldest ${dec(w.oldest_age_s, 0)} s` : ""}</span>`);
  } catch (_) { /* reported by ready */ }
  if (S.config) {
    out.push(`<span class="pill">autonomy ${esc(S.config.autonomy.default_level)}</span>`);
    out.push(`<span class="pill">fixtures: ${esc(S.config.fixtures.label)} · ${esc(S.config.fixtures.reading)} reading</span>`);
  }
  $("health").innerHTML = out.join("");
}

async function refreshIncidents() {
  try {
    S.incidents = (await api("/incidents")).incidents;
  } catch (e) { return; }
  $("incidents").innerHTML = S.incidents.slice().reverse().map((i) => `
    <li data-id="${esc(i.id)}" class="${i.id === S.selected ? "active" : ""}">
      <div class="line1"><b>${esc(i.id)}</b>
        <span class="badges"><span class="badge sev-${esc(i.severity)}">${esc(i.severity)}</span>
        <span class="badge st st-${esc(i.status)}">${esc(i.status)}</span></span></div>
      <div class="sum">${esc(i.summary)}</div>
      <div class="small muted">${bst(i.opened_at)}</div>
    </li>`).join("") || `<li class="muted small">No incidents yet.</li>`;
}

async function loadIncident(id, quiet) {
  try {
    const [view, hist] = await Promise.all([api(`/incidents/${encodeURIComponent(id)}`),
      api(`/history/${encodeURIComponent(id)}`)]);
    const changed = id !== S.selected || !S.view || view.version !== S.view.version;
    S.selected = id; S.view = view; S.history = hist.events;
    if (changed) { renderRoom(); location.hash = id; }
    if (!quiet) refreshIncidents();
  } catch (e) { if (!quiet) toast(e); }
}

// ------------------------------------------------------------------ incident room
function renderRoom() {
  const v = S.view;
  if (!v) return;
  const passed = new Set(["DETECTED", ...S.history.filter((e) => e.event_type === "status_changed").map((e) => e.after.status)]);
  const src = v.source || {};
  $("room").innerHTML = `
    <section class="card">
      <div class="inc-head">
        <div>
          <h2>${esc(v.id)} · ${esc(v.service)}</h2>
          <div class="small muted">opened ${bst(v.opened_at)} · source ${esc(src.kind || "?")} ${esc(src.scenario || "")}
            ${src.reading ? `(${esc(src.reading)} reading, ${esc(src.label || "simulated")})` : ""}</div>
        </div>
        <div class="badges">
          <span class="badge sev-${esc(v.severity)}">${esc(v.severity)}</span>
          <span class="badge st st-${esc(v.status)}">${esc(v.status)}</span>
        </div>
      </div>
      <p>${esc(v.summary)}</p>
      ${v.severity_reason ? `<p class="small"><b>Severity reason:</b> ${esc(v.severity_reason)}</p>` : ""}
      <div class="lifecycle">${STATUSES.map((s) => `<span class="${s === v.status ? "now" : passed.has(s) ? "passed" : ""}">${s}</span>`).join("")}</div>
      ${(v.escalations || []).map((e) => `<div class="flag"><b>Escalated</b> ${bst(e.at)} by ${esc(e.actor)}: ${esc(e.reason)}</div>`).join("")}
    </section>
    ${renderObserve(v)}
    ${renderAttribute(v)}
    ${renderImpact(v)}
    ${renderPlan(v)}
    ${renderHistory()}`;
}

function renderObserve(v) {
  const ind = v.indicator;
  if (!ind) return "";
  const m = ind.measurements.request_observations;
  const mm = ind.measurements.metric_series;
  const ev = ind.evaluation;
  const anomalies = (v.anomalies || []).map((a) => `<li><b>${esc(a.kind)}</b> (${esc(a.scope)}): ${esc(a.detail || "")}
    ${(a.evidence || []).map((i) => evLink(i)).join("")}</li>`).join("");
  return `
  <section class="card stage">
    <h3>Observe <span class="tag">R1 honest SLI</span></h3>
    <div class="grid">
      <div class="kpi"><div class="l">User-visible SLI</div><div class="v">${pct(m.sli, 3)}</div>
        <div class="small muted">${num(m.user_visible_failed)} failed / ${num(m.user_visible_total)} at ${esc(m.measured_at)}</div></div>
      <div class="kpi"><div class="l">Single-window burn (${esc(ev.single_window)})</div><div class="v">${burn(ev.single_window_burn)}</div>
        <div class="small muted">objective ${pct(ev.objective, 1)} · allowed ${pct(ev.allowed_error_rate, 2)}</div></div>
      <div class="kpi"><div class="l">Budget remaining (${esc(ev.budget_window_days)} d)</div><div class="v">${pct(ev.remaining_fraction, 2)}</div>
        <div class="small muted">${num(Math.round(ev.consumed_failures))} of ${num(Math.round(ev.allowed_failures || 0))} allowed failures</div></div>
      <div class="kpi"><div class="l">Paging tier</div><div class="v">${ev.paging_tier ? `tier ${ev.paging_tier}` : "none"}</div>
        <div class="small muted">${ev.minutes_to_page != null ? `tier 1 would page in ${dec(ev.minutes_to_page, 1)} min at this rate` : ""}</div></div>
      <div class="kpi"><div class="l">Both paths</div><div class="v">${ind.paths_agree ? "agree" : "DIFFER"}</div>
        <div class="small muted">metric_series: ${num(mm.user_visible_failed)} / ${num(mm.user_visible_total)}</div></div>
    </div>
    <div class="assume"><b>Assumption (A3):</b> ${esc(ev.assumption)} <br><b>Budget traffic:</b> ${esc(ev.traffic_basis)}</div>
    <table><thead><tr><th>Tier</th><th>Long</th><th class="num">Long burn</th><th>Short</th><th class="num">Short burn</th>
      <th class="num">Factor</th><th>Fires</th><th>Decision</th></tr></thead><tbody>
      ${ev.tiers.map((t) => `<tr class="${t.fires ? "fires" : ""}"><td>${t.tier}</td><td>${esc(t.long_window)}</td>
        <td class="num" title="${esc(t.long_basis)}">${burn(t.long_burn)}</td><td>${esc(t.short_window)}</td>
        <td class="num" title="${esc(t.short_basis)}">${burn(t.short_burn)}</td><td class="num">${t.factor}×</td>
        <td class="${t.fires ? "yes" : "no"}">${t.fires ? "FIRES" : "no"}</td><td class="small">${esc(t.reason)}</td></tr>`).join("")}
    </tbody></table>
    <h3 class="small">Exclusions (each rule explains itself)</h3>
    <table><thead><tr><th>Rule</th><th class="num">Removed</th><th class="num">SLI without this rule</th><th>Explanation</th></tr></thead><tbody>
      ${m.exclusions.map((x) => `<tr><td class="mono">${esc(x.rule)}</td><td class="num">${num(x.removed)}</td>
        <td class="num">${pct(x.sli_without_rule, 3)}</td><td class="small">${esc(x.explanation)}</td></tr>`).join("")}
    </tbody></table>
    <div class="grid">
      <div class="kpi"><div class="l">Canary health (real user pain)</div><div class="v">${pct(m.canary.error_rate)}</div>
        <div class="small muted">${num(m.canary.failed)} failed of ${num(m.canary.requests)} canary requests</div></div>
      <div class="kpi"><div class="l">Shed rate (real user pain)</div><div class="v">${pct(m.shed.rate, 1)}</div>
        <div class="small muted">${num(m.shed.requests)} requests shed by the limiter</div></div>
    </div>
    ${anomalies ? `<details><summary>Why an incident was opened</summary><ul class="plain small">${anomalies}</ul></details>` : ""}
    <div class="row" style="margin-top:8px">
      <label class="small">What if the objective were
        <input id="whatif" type="number" step="0.0001" min="0.5" max="0.99999" value="0.99" style="width:90px"></label>
      <button id="whatif-go">Recompute from stored counts</button>
    </div>
    <div id="whatif-out" class="small"></div>
  </section>`;
}

function renderAttribute(v) {
  const a = v.attribution;
  if (!a) return "";
  const fm = a.failure_mode || {};
  const c = v.cause;
  const evid = v.evidence || a.evidence || {};
  const evBlock = ["metric", "log", "span"].map((k) =>
    `<div><b class="small">${k}</b> ${(evid[k] || []).map((i) => evLink(i)).join("") || `<span class="muted small">none</span>`}</div>`).join("");
  const causeHtml = c ? `
    <div class="cause">
      <div><b>${esc(c.wording || "caused by")}</b>: ${esc(c.statement || "")}</div>
      <dl class="kv">
        <dt>Object</dt><dd class="mono">${esc(c.object)}</dd>
        ${(c.fields || []).map((f) => `<dt>Field</dt><dd><span class="mono">${esc(f.field)}</span>: ${esc(f.previous_value)} → ${esc(f.current_value)}
          <span class="small muted">(${esc(f.strength)}: ${esc(f.effect || "")})</span></dd>`).join("")}
        <dt>Change event</dt><dd>${evLink(c.change_event, `commit ${c.change_event}`)} <span class="small muted">${esc(c.repository)}/${esc(c.path)}</span></dd>
        <dt>People</dt><dd>${Object.entries(c.people || {}).map(([k, p]) => p && p.id ? `${k}: ${esc(p.id)} <span class="small muted">(${esc(p.kind)})</span>` : "").filter(Boolean).join(" · ")}</dd>
        <dt>Times</dt><dd>committed ${bst(c.times?.committed_at)} · merged ${bst(c.times?.merged_at)} · synced ${bst(c.times?.synced_at)}</dd>
        <dt>Emergency</dt><dd class="small">${esc(c.emergency_reading?.reading)}</dd>
      </dl>
    </div>` : (v.declined || []).map((d) => `
    <div class="declined"><b>Declined to attribute</b>: ${esc(d.reason)}
      <div class="small"><b>Missing evidence:</b> ${(d.missing || []).map(esc).join("; ")}</div></div>`).join("");
  const ruled = (v.ruled_out?.length ? v.ruled_out : a.ruled_out || []).map((r) => `<li><b>${esc(r.alternative)}</b>: ${esc(r.why)}
      ${(r.evidence || []).map((i) => evLink(i)).join("")}</li>`).join("");
  const gaps = (a.missing_span_analysis || []).map((g) => `<li>${evLink(g.client_span)} (owner ${esc(g.owner)}):
      missing ${esc(g.missing)}; supports "${esc(g.supports)}". <b>${esc(g.conclusion)}</b>
      <div class="small muted">competing explanations: ${(g.alternatives || []).map(esc).join("; ")}<br>
      checks: ${(g.checks || []).map(esc).join("; ")}</div></li>`).join("");
  const flags = (a.untrusted_flags || []).map((f) => `<div class="flag">Suspected prompt injection in ${esc(f.source)}
      ${evLink(f.record)}: "${esc(f.phrase)}". Flagged as evidence, never followed.</div>`).join("");
  return `
  <section class="card stage">
    <h3>Attribute <span class="tag">R2 evidence</span></h3>
    <p class="small"><b>Failure mode:</b> <span class="mono">${esc(fm.code)}</span> ${esc(fm.label || "")}
      ${(fm.reporters || []).length ? `· reporters ${fm.reporters.map(esc).join(", ")}` : ""}</p>
    ${(fm.absent || []).length ? `<p class="small muted"><b>Absent signals:</b> ${fm.absent.map(esc).join("; ")}</p>` : ""}
    ${causeHtml}
    <h3 class="small">Evidence links</h3>${evBlock}
    ${ruled ? `<h3 class="small" style="margin-top:10px">Ruled-out alternatives</h3><ul class="plain small">${ruled}</ul>` : ""}
    ${gaps ? `<h3 class="small">Missing spans (absence is never proof)</h3><ul class="plain small">${gaps}</ul>` : ""}
    ${flags}
    <p class="small muted">Sources searched: ${(a.sources_searched || []).map(esc).join(", ") || "n/a"}</p>
  </section>`;
}

function renderImpact(v) {
  const im = v.impact;
  if (!im) return "";
  const aff = im.affected || {};
  const iv = im.internal_vs_user || {};
  return `
  <section class="card stage">
    <h3>Impact <span class="tag">R3 blast radius + severity</span></h3>
    <p class="small"><b>Scope:</b> ${esc(im.scope?.kind)} ${im.scope?.pod ? `· pod <span class="mono">${esc(im.scope.pod)}</span>` : ""}
      ${(im.scope?.failing_services || []).length ? `· failing ${im.scope.failing_services.map(esc).join(", ")}` : ""}</p>
    <p class="small"><b>Affected services (dependency path):</b> ${(aff.services || []).map((s) => `<span class="mono">${esc(s)}</span>`).join(" → ") || "none"}</p>
    <table><thead><tr><th>Route</th><th class="num">User-visible requests</th><th class="num">Failed</th><th class="num">Error rate</th><th>Via</th></tr></thead><tbody>
      ${(aff.routes || []).map((r) => `<tr><td class="mono">${esc(r.route)}</td><td class="num">${num(r.requests)}</td><td class="num">${num(r.failed)}</td>
        <td class="num">${pct(r.error_rate)}</td><td>${(r.via || []).map(esc).join(", ")}</td></tr>`).join("") || `<tr><td colspan="5" class="muted">no route-level failure</td></tr>`}
      <tr><td><b>all user-visible</b></td><td class="num">${num(aff.user_visible?.requests)}</td><td class="num">${num(aff.user_visible?.failed)}</td>
        <td class="num">${pct(aff.user_visible?.error_rate)}</td><td></td></tr>
    </tbody></table>
    <table><thead><tr><th>Internal (attempts)</th><th>User-visible</th><th>Error-rate ratio</th><th>Load amplification</th><th>Attempts per failed request</th></tr></thead><tbody>
      <tr><td>${pct(iv.internal_error_rate)}</td><td>${pct(iv.user_visible_error_rate)}</td><td>${dec(iv.error_rate_ratio)}</td>
        <td>${dec(iv.load_amplification)}×</td><td>${dec(iv.attempts_per_failed_request, 1)}</td></tr></tbody></table>
    <p class="small muted">${esc(iv.source)} · counters: ${(iv.counters || []).map((c) => evLink(c.id, `${c.name}=${num(c.value)}`)).join("") || "none"}<br>
      Budget charged: ${num(iv.budget_charged?.failures)} failures, ${esc(iv.budget_charged?.basis)}. ${esc(iv.readings)}</p>
    ${(im.not_widened || []).length ? `<details><summary>Not widened into the blast radius (${im.not_widened.length})</summary><ul class="plain small">
      ${im.not_widened.map((n) => `<li><span class="mono">${esc(n.service)}</span>: ${esc(n.why)}</li>`).join("")}</ul></details>` : ""}
  </section>`;
}

function canApprove() {
  const role = $("who-role").value;
  return (S.config?.permissions?.approve_action || []).includes(role);
}

function renderPlan(v) {
  const p = v.plan;
  if (!p) return "";
  const actions = Object.values(p.actions || {});
  const awaiting = v.status === "AWAITING_APPROVAL";
  const approvers = (S.config?.permissions?.approve_action || []).join(", ");
  return `
  <section class="card stage">
    <h3>Decide <span class="tag">R4 ladder + safety chain</span></h3>
    <p class="small"><b>Outcome:</b> ${esc(p.next_status)}: ${esc(p.reason)}</p>
    <p class="small muted">Autonomy ${esc(p.autonomy)} · clock ${bst(p.clock?.now)} (${esc(p.clock?.basis)})</p>
    ${p.contention ? `<div class="flag"><b>Two controllers contending</b> for <span class="mono">${esc(p.contention.object)}</span>:
      ${esc(p.contention.reason)} ${(p.contention.evidence || []).map((i) => evLink(i)).join("")}</div>` : ""}
    <div class="ladder">${(p.ladder || []).map((r) => `<div class="rung ${r.applicable ? "on" : ""}" title="${esc(r.why)}">
      <b>${esc(r.level.replaceAll("_", " "))}</b><span>${esc(r.why)}</span></div>`).join("")}</div>
    ${actions.map((a) => `
      <div class="action final-${esc(a.final)}">
        <div class="action-head">
          <div><b>${esc(a.action_id)}</b> · ${esc(a.ladder_level.replaceAll("_", " "))} via <b>${esc(a.path)}</b>
            on <span class="mono">${esc(a.target)}</span> ${whoTag("agent")}</div>
          <span class="badge ${a.final === "REFUSE" ? "sev-SEV-1" : a.final === "ALLOW" ? "st-RESOLVED" : "sev-SEV-2"}">${esc(a.state)} · ${esc(a.final)}</span>
        </div>
        <div class="small">${(a.changes || []).map((c) => `<span class="mono">${esc(c.field || c.route)}</span> ${esc(c.from)} → ${esc(c.to)}`).join(" · ")}
          ${a.how ? `<span class="muted">(${esc(a.how)})</span>` : ""}</div>
        <div class="small muted">idempotency: ${esc(a.idempotency)} · reversible: ${a.reversibility?.reversible ? "yes" : "NO"} (${esc(a.reversibility?.assessment)})
          · blast radius: ${(a.blast_radius?.services || a.blast_radius?.routes || []).map(esc).join(", ")}
          ${(a.blast_radius?.beyond_incident || []).length ? `<b>beyond the incident: ${a.blast_radius.beyond_incident.map(esc).join(", ")}</b>` : ""}</div>
        <div class="guards">${(a.guards || []).map((g) => `<span class="g ${esc(g.verdict)}" title="${esc(g.reason)}">${esc(g.guard.replaceAll("_", " "))}: ${esc(g.verdict === "HOLD_FOR_APPROVAL" ? "HOLD" : g.verdict)}</span>`).join("")}</div>
        <details><summary>Guard reasons (in chain order)</summary><table><tbody>
          ${(a.guards || []).map((g) => `<tr class="${g.verdict === "REFUSE" ? "refused-row" : ""}"><td class="mono">${esc(g.guard)}</td><td>${esc(g.verdict)}</td><td class="small">${esc(g.reason)}</td></tr>`).join("")}
        </tbody></table></details>
        ${a.approved_by ? `<p class="small">Approved by ${whoTag("human")} <b>${esc(a.approved_by)}</b></p>` : ""}
        ${awaiting && a.requires_approval && a.state === "proposed" ? `
          <div class="approve">
            <input data-rationale="${esc(a.action_id)}" placeholder="Rationale (recorded with your name)">
            <button class="primary" data-approve="${esc(a.action_id)}">Approve exactly this</button>
            <button class="danger" data-reject="${esc(a.action_id)}">Reject</button>
            ${canApprove() ? "" : `<span class="small muted">Your role cannot approve; needs one of: ${esc(approvers)}</span>`}
          </div>` : ""}
      </div>`).join("")}
  </section>`;
}

function renderHistory() {
  return `
  <section class="card stage">
    <h3>History <span class="tag">append-only</span></h3>
    <table><thead><tr><th>Time (BST)</th><th>Event</th><th>Actor</th><th>Record</th><th>Note / before → after</th></tr></thead><tbody>
      ${S.history.map((e) => `<tr class="${e.event_type === "action_refused" ? "refused-row" : ""}"><td class="small">${bst(e.timestamp)}</td>
        <td class="mono">${esc(e.event_type)}</td><td>${esc(e.actor)} ${whoTag(e.role)}</td><td class="mono small">${esc(e.record_id)}</td>
        <td class="small">${esc(e.note)}${e.before && Object.keys(e.before).length ? ` <span class="muted">${esc(JSON.stringify(e.before))} → ${esc(JSON.stringify(e.after))}</span>` : ""}</td></tr>`).join("")}
    </tbody></table>
  </section>`;
}

// ------------------------------------------------------------------ actions
async function decide(actionId, decision) {
  const name = $("who-name").value.trim();
  if (!name) { toast(new Error("Enter your name first: every approval names a human.")); $("who-name").focus(); return; }
  const rationale = document.querySelector(`[data-rationale="${CSS.escape(actionId)}"]`)?.value || "";
  try {
    await api(`/incidents/${encodeURIComponent(S.selected)}/approvals`, { method: "POST", body: JSON.stringify({
      action_id: actionId, decision, approver: name, role: $("who-role").value, rationale }) });
    await loadIncident(S.selected);
  } catch (e) { toast(e); }
}

async function whatIf() {
  const obj = parseFloat($("whatif").value);
  try {
    const r = await api(`/incidents/${encodeURIComponent(S.selected)}/indicator?objective=${encodeURIComponent(obj)}`);
    const ev = r.evaluation;
    $("whatif-out").innerHTML = `Measured SLI unchanged: <b>${pct(r.measured_sli, 3)}</b> (${num(r.stored_counts.failed)} / ${num(r.stored_counts.total)}).
      At ${pct(ev.objective, 2)}: allowed ${pct(ev.allowed_error_rate, 2)}, burn ${burn(ev.single_window_burn)},
      budget remaining ${pct(ev.remaining_fraction)}, paging tier ${ev.paging_tier || "none"};
      tiers firing: ${ev.tiers.filter((t) => t.fires).map((t) => t.tier).join(", ") || "none"}. <span class="muted">${esc(r.recomputed_from)}</span>`;
  } catch (e) { toast(e); }
}

async function openEvidence(id) {
  try {
    const r = await api(`/incidents/${encodeURIComponent(S.selected)}/evidence/${encodeURIComponent(id)}`);
    $("drawer-title").textContent = `${r.type} ${id}`;
    $("drawer-body").textContent = JSON.stringify(r.record, null, 2);
    $("drawer").classList.add("open");
    $("drawer").setAttribute("aria-hidden", "false");
  } catch (e) { toast(e); }
}

async function run(mode) {
  const scenario = $("scenario").value;
  const reading = $("reading").value;
  $("run-result").textContent = "running…";
  try {
    const r = await api("/analyses", { method: "POST", body: JSON.stringify({ scenario, reading, mode: mode === "inline" ? "inline" : undefined }) });
    if (r.incident_id) {
      $("run-result").textContent = `${r.incident_id}: ended at ${r.ended_at || "executing"}`;
      await refreshIncidents();
      await loadIncident(r.incident_id);
    } else if (r.status === "queued") {
      $("run-result").textContent = `queued (${r.key}); the worker will pick it up`;
    } else {
      $("run-result").textContent = `no incident: ${r.reason}`;
    }
  } catch (e) { $("run-result").textContent = ""; toast(e); }
}

// ------------------------------------------------------------------ wiring
document.addEventListener("click", (ev) => {
  const t = ev.target.closest("[data-id],[data-ev],[data-approve],[data-reject]");
  if (!t) return;
  if (t.dataset.id) loadIncident(t.dataset.id);
  else if (t.dataset.ev) openEvidence(t.dataset.ev);
  else if (t.dataset.approve) decide(t.dataset.approve, "approve");
  else if (t.dataset.reject) decide(t.dataset.reject, "reject");
});
document.addEventListener("click", (ev) => { if (ev.target.id === "whatif-go") whatIf(); });
$("drawer-close").onclick = () => { $("drawer").classList.remove("open"); $("drawer").setAttribute("aria-hidden", "true"); };
$("run-inline").onclick = () => run("inline");
$("run-queued").onclick = () => run("queued");
$("who-name").value = localStorage.getItem("cbo-name") || "";
$("who-name").onchange = () => localStorage.setItem("cbo-name", $("who-name").value.trim());
$("who-role").onchange = () => { localStorage.setItem("cbo-role", $("who-role").value); renderRoom(); };

async function init() {
  try {
    S.config = await api("/config/view");
    const humanRoles = Object.entries(S.config.roles).filter(([k]) => k !== "agent");
    $("who-role").innerHTML = humanRoles.map(([k, label]) => `<option value="${esc(k)}">${esc(label)}</option>`).join("");
    $("who-role").value = localStorage.getItem("cbo-role") || "sre_on_call";
  } catch (e) { toast(e); }
  try {
    const sc = await api("/scenarios");
    $("fixtures-label").textContent = `Fixtures are ${sc.label}; default reading: ${sc.reading}.`;
    const ids = [...new Map(sc.scenarios.map((e) => [e.id, e])).values()];
    $("scenario").innerHTML = ids.map((e) => `<option value="${esc(e.id)}">${esc(e.id)} · ${esc(e.title || "")}</option>`).join("");
  } catch (e) { toast(e); }
  await Promise.all([refreshHealth(), refreshIncidents()]);
  const first = location.hash.slice(1) || S.incidents.at(-1)?.id;
  if (first) loadIncident(first, true);
  setInterval(() => { refreshHealth(); refreshIncidents(); if (S.selected) loadIncident(S.selected, true); }, 5000);
}
init();
