"use strict";
// Operator UI. Every control calls a real API endpoint; nothing here computes risk.

const S = { queue: null, selected: null, cases: [], selectedCase: null, meta: null, dmas: [], context: null };
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function store(key, val) {
  try { if (val === undefined) return sessionStorage.getItem(key); sessionStorage.setItem(key, val); } catch (e) { return null; }
  return null;
}
let adminToken = store("nh_admin") || "";

function actor() {
  return `${$("actorRole").value}:${($("actorName").value || "operator").trim().slice(0, 40)}`;
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (opts.json !== undefined) { headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.json); }
  if (opts.admin) headers["X-Admin-Token"] = adminToken;
  const res = await fetch(path, { method: opts.method || "GET", headers, body: opts.body });
  const text = await res.text();
  let data; try { data = JSON.parse(text); } catch (e) { data = text; }
  if (!res.ok) throw new Error((data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : `HTTP ${res.status}`);
  return data;
}

function badge(band, conf) {
  const label = conf === null || conf === undefined ? "unknown" : `${band} ${Number(conf).toFixed(2)}`;
  return `<span class="badge b-${esc(band)}">${esc(label)}</span>`;
}

// ---------------------------------------------------------------------------------------------
async function refresh() {
  try {
    const [status, queue] = await Promise.all([api("/api/status"), api("/api/queue")]);
    S.queue = queue;
    renderStatus(status);
    renderQueue();
    if (S.selected) await selectItem(S.selected, false);
  } catch (e) {
    $("banner").hidden = false;
    $("banner").className = "banner fallback";
    $("banner").textContent = `Cannot reach the API: ${e.message}`;
  }
}

function renderStatus(st) {
  const roleChips = Object.entries(st.role_health).map(([r, h]) => {
    const cls = h.status === "ok" ? "good" : "bad";
    return `<span class="chip ${cls}" title="${esc(h.detail || h.version || "")}">${esc(r)}: ${esc(h.status)}</span>`;
  }).join("");
  const modeCls = st.mode === "normal" ? "good" : st.mode === "degraded" ? "warnc" : "bad";
  $("statusChips").innerHTML = [
    `<span class="chip" title="Latest event time in the ingested data">data clock ${esc(st.data_clock)}</span>`,
    `<span class="chip ${modeCls}">mode: ${esc(st.mode)}</span>`,
    `<span class="chip ${st.global_ingest_status === "ok" ? "good" : "warnc"}">ingest: ${esc(st.global_ingest_status)}</span>`,
    `<span class="chip ${st.review_required_count ? "warnc" : ""}">${st.review_required_count} need review</span>`,
    `<span class="chip ${st.case_db === "ok" ? "good" : "bad"}">case DB: ${st.case_db === "ok" ? "ok" : "unavailable"}</span>`,
    `<span class="chip">scenarios: ${esc(st.applied_scenarios.join(", ") || "none")}</span>`,
    roleChips,
    `<span class="chip" title="policy version">${esc(st.policy_version)}</span>`,
  ].join("");
  const b = $("banner");
  const msgs = [];
  if (st.mode === "fallback") msgs.push("FALLBACK RANKER ACTIVE - intelligence unavailable; every item needs manual review. No auto-dispatch.");
  if (st.degraded_dmas.length) msgs.push(`DEGRADED MODE for ${st.degraded_dmas.join(", ")} - feeds stale/offline; confidence capped, last known values shown with their timestamps.`);
  if (st.case_db !== "ok") msgs.push("Case database unavailable - queue and evidence are read-only; case actions are disabled.");
  const down = Object.entries(st.role_health).filter(([, h]) => h.status !== "ok").map(([r]) => r);
  if (down.length && st.mode !== "fallback") msgs.push(`Role(s) unavailable: ${down.join(", ")} - fusing remaining roles; gap shown on each item.`);
  b.hidden = !msgs.length;
  b.className = "banner" + (st.mode === "fallback" ? " fallback" : "");
  b.textContent = msgs.join("  |  ");
  renderRoleToggles(st);
}

function renderQueue() {
  const q = S.queue;
  const hide = $("hideMonitor").checked;
  const rows = q.items.filter((it) => !(hide && it.next_step.code === "monitor")).map((it) => {
    const crew = it.crew_suggestion ? (it.crew_suggestion.crew_id || "none free") : "-";
    const caseTxt = it.active_case ? `${esc(it.active_case.case_id)} (${esc(it.active_case.status)})` : "";
    return `<tr data-dma="${esc(it.dma_id)}" class="${it.dma_id === S.selected ? "sel" : ""} ${it.mode === "degraded" ? "degraded" : ""}">
      <td>#${it.rank}</td>
      <td><strong>${esc(it.dma_id)}</strong><div class="muted small">${esc(it.dma_name)}</div></td>
      <td>${it.priority_score.toFixed(1)}<div class="bar"><span style="width:${Math.min(100, it.priority_score)}%"></span></div></td>
      <td>${badge(it.confidence_band, it.confidence)}${it.review_required ? '<div class="flag">review required</div>' : ""}</td>
      <td>${esc(it.status_label)}<div class="muted small">${esc(it.next_step.text)}</div></td>
      <td>${esc(crew)}</td><td>${caseTxt}</td></tr>`;
  }).join("");
  $("queueTable").innerHTML = `<thead><tr><th>Rank</th><th>DMA</th><th>Priority</th><th>Confidence</th><th>Status / next step</th><th>Crew (suggested)</th><th>Case</th></tr></thead><tbody>${rows}</tbody>`;
  $("queueTable").querySelectorAll("tbody tr").forEach((tr) => tr.addEventListener("click", () => selectItem(tr.dataset.dma)));
  $("crewPlan").textContent = `Policy ${q.policy_version} · data clock ${q.as_of} · crew plan: ` +
    (q.crew_plan.map((p) => `${p.dma_id}→${p.crew_id}${p.review_required ? " (needs review)" : ""}`).join(", ") || "none") +
    " · the platform never dispatches automatically.";
}

async function selectItem(dma, switchTab = true) {
  S.selected = dma;
  renderQueue();
  const it = await api(`/api/queue/${encodeURIComponent(dma)}`);
  if (switchTab) showTab("queue");
  $("detail").innerHTML = renderDetail(it);
  const openBtn = $("openCase");
  if (openBtn) openBtn.addEventListener("click", () => openCase(it.dma_id));
  const goBtn = $("goCase");
  if (goBtn) goBtn.addEventListener("click", () => { showTab("cases"); selectCase(goBtn.dataset.case); });
}

function renderDetail(it) {
  const f = it.data_freshness || {};
  const factors = it.factors.map((x) => `<tr><td>${esc(x.name)}</td><td>${x.score ?? x.value ?? ""}</td><td>${x.confidence ?? ""}</td><td>${x.weight ?? ""}</td><td>${x.contribution ?? ""}${x.available === false ? ' <span class="flag">unavailable</span>' : ""}</td></tr>`).join("");
  const conflicts = it.conflicts.length ? it.conflicts.map((c) => `<div class="callout"><strong>${esc(c.rule)}</strong>: ${esc(c.description)}<div class="small">Effect: ${esc(c.effect)}</div></div>`).join("") : '<p class="muted small">No conflicting signals detected.</p>';
  const alts = it.alternatives.map((a) => `<tr><td>${esc(a.hypothesis)}</td><td>${esc(a.assessment)}</td><td class="small">${esc(a.basis)}</td></tr>`).join("");
  const roles = Object.entries(it.roles || {}).map(([name, r]) => {
    if (!r) return `<details><summary>${esc(name)} - unavailable</summary><p class="flag">Role down or disabled; fused without it.</p></details>`;
    const ev = r.evidence.map((e) => `<li><strong>${esc(e.label)}:</strong> ${esc(e.value)} <span class="muted small">[${esc(e.source)}]</span></li>`).join("");
    return `<details><summary>${esc(name)} - score ${r.score}, confidence ${r.confidence}${r.patterns.length ? " · " + esc(r.patterns.join(", ")) : ""}</summary><ul>${ev}</ul>${r.caveats.length ? `<ul class="small muted">${r.caveats.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>` : ""}</details>`;
  }).join("");
  const caseBlock = it.active_case
    ? `<p>Active case <strong>${esc(it.active_case.case_id)}</strong> · status <strong>${esc(it.active_case.status)}</strong> · owner ${esc(it.active_case.owner || "unassigned")} · sent to ${esc(it.active_case.sent_to_crew || "-")}</p><button id="goCase" data-case="${esc(it.active_case.case_id)}" class="secondary">Open case</button>`
    : `<button id="openCase">Open case for ${esc(it.dma_id)}</button> <span class="muted small">(creates a human-owned case; nothing is dispatched)</span>`;
  return `
    <h2>#${it.rank} ${esc(it.dma_id)} · ${esc(it.dma_name)}</h2>
    <p>${badge(it.confidence_band, it.confidence)} ${it.review_required ? '<span class="flag">REVIEW REQUIRED</span>' : ""} <span class="muted">mode: ${esc(it.mode)} · priority ${it.priority_score}</span></p>
    <p><strong>${esc(it.status_label)}</strong> - ${esc(it.primary_hypothesis)}</p>
    <p><strong>Next step:</strong> ${esc(it.next_step.text)}<br><span class="small muted">${it.crew_suggestion ? esc((it.crew_suggestion.crew_id ? it.crew_suggestion.crew_id + " - " : "") + it.crew_suggestion.note) : ""}</span></p>
    ${caseBlock}
    <h3>Explanation (bound to stored evidence)</h3>
    <div class="explain">${esc(it.explanation.en)}</div>
    <h3>সতর্কবার্তা (Bangla alert)</h3>
    <div class="bn" lang="bn">${esc(it.explanation.bn)}</div>
    <h3>Where signals disagree</h3>${conflicts}
    <h3>What humans still decide</h3><ul>${it.human_decisions.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>
    <h3>Caveats &amp; gaps</h3><ul>${it.caveats.map((c) => `<li>${esc(c)}</li>`).join("") || "<li class='muted'>none</li>"}</ul>
    <h3>Data freshness</h3>
    <dl class="kv"><dt>Data clock</dt><dd>${esc(f.data_clock)}</dd><dt>Metrics as of</dt><dd>${esc(f.metrics_as_of || "-")}</dd>
      <dt>Pressure feed</dt><dd>${esc(f.pressure_feed_status || "-")}${f.pressure_last_live_at ? ` (last live ${esc(f.pressure_last_live_at)}, ${esc(f.pressure_delay_min)} min)` : ""}</dd>
      <dt>Rank basis</dt><dd>${esc(f.rank_basis_as_of || "current data")}</dd></dl>
    <h3>Ranking factors</h3>
    <div class="table-wrap"><table><thead><tr><th>Factor</th><th>Score/value</th><th>Conf.</th><th>Weight</th><th>Contribution</th></tr></thead><tbody>${factors}</tbody></table></div>
    <h3>Alternatives considered</h3>
    <div class="table-wrap"><table><thead><tr><th>Hypothesis</th><th>Assessment</th><th>Basis</th></tr></thead><tbody>${alts}</tbody></table></div>
    <h3>Policy rules fired</h3><ul>${it.policy_rules_fired.map((r) => `<li><strong>${esc(r.rule)}</strong> - ${esc(r.detail)}</li>`).join("") || "<li class='muted'>none</li>"}</ul>
    <h3>Evidence by intelligence role</h3>${roles}
    <p class="muted small">Policy ${esc(it.policy_version)} · ${esc(it.explanation.generator)}</p>`;
}

async function openCase(dma) {
  try {
    const c = await api("/api/cases", { method: "POST", json: { dma_id: dma, actor: actor() } });
    await refresh();
    showTab("cases");
    await loadCases();
    await selectCase(c.case_id);
  } catch (e) { alert(e.message); }
}

// ---------------------------------------------------------------------------------------------
async function loadCases() {
  try {
    S.cases = await api("/api/cases");
    if (!S.meta) S.meta = await api("/api/cases/meta");
    $("caseTable").innerHTML = `<thead><tr><th>Case</th><th>DMA</th><th>Status</th><th>Owner</th><th>Sent to</th><th>Next step</th></tr></thead><tbody>${
      S.cases.map((c) => `<tr data-case="${esc(c.case_id)}" class="${c.case_id === S.selectedCase ? "sel" : ""}"><td>${esc(c.case_id)}</td><td>${esc(c.dma_id)}</td><td><strong>${esc(c.status)}</strong></td><td>${esc(c.owner || "-")}</td><td>${esc(c.sent_to_crew || "-")}</td><td class="small">${esc(c.next_step)}</td></tr>`).join("") || '<tr><td colspan="6" class="muted">No cases yet.</td></tr>'}</tbody>`;
    $("caseTable").querySelectorAll("tbody tr[data-case]").forEach((tr) => tr.addEventListener("click", () => selectCase(tr.dataset.case)));
  } catch (e) {
    $("caseTable").innerHTML = `<tr><td class="err">${esc(e.message)}</td></tr>`;
  }
}

async function selectCase(id) {
  S.selectedCase = id;
  let c;
  try { c = await api(`/api/cases/${encodeURIComponent(id)}`); } catch (e) { $("caseDetail").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (!S.context) S.context = await api("/api/context");
  const allowed = Object.entries(S.meta.actions).filter(([, from]) => from.includes(c.status)).map(([a]) => a);
  const crews = S.context.crews.map((cr) => `<option value="${esc(cr.crew_id)}">${esc(cr.crew_id)} - ${esc(cr.crew_name)} (${esc(cr.crew_type)}, ${esc(cr.status)})</option>`).join("");
  const timeline = c.events.map((e) => `<li><strong>${esc(e.action)}</strong> ${e.from_status ? esc(e.from_status) + " → " : ""}${esc(e.to_status || "")} · ${esc(e.actor)} · ${esc(e.ts)}${e.data_clock ? ` <span class="muted small">(data clock ${esc(e.data_clock)})</span>` : ""}<div class="small muted">${esc(JSON.stringify(e.details))}</div></li>`).join("");
  $("caseDetail").innerHTML = `
    <h2>${esc(c.case_id)} · ${esc(c.dma_id)}</h2>
    <dl class="kv"><dt>Status</dt><dd><strong>${esc(c.status)}</strong></dd><dt>Owner</dt><dd>${esc(c.owner || "unassigned")}</dd>
      <dt>Sent to crew</dt><dd>${esc(c.sent_to_crew || "-")}</dd><dt>Assignee role</dt><dd>${esc(c.assignee_role || "-")}</dd>
      <dt>Next step</dt><dd>${esc(c.next_step)}</dd><dt>Hypothesis</dt><dd>${esc(c.hypothesis)}</dd>
      <dt>At opening</dt><dd>priority ${c.priority_at_open}, confidence ${c.confidence_at_open ?? "n/a"}, review required: ${c.review_required_at_open ? "yes" : "no"}</dd>
      <dt>Linked work orders</dt><dd>${esc(c.linked_wo_ids.join(", ") || "-")}</dd><dt>Resolution</dt><dd>${esc(c.resolution_code || "-")}</dd></dl>
    <h3>Take action</h3>
    ${allowed.length ? `<div class="row"><select id="actSel">${allowed.map((a) => `<option>${a}</option>`).join("")}</select></div>
    <div id="actFields"></div><div class="row"><button id="actBtn">Record action</button></div><p id="actErr" class="err"></p>` : '<p class="muted">Case is closed; no further actions.</p>'}
    <h3>Audit trail (append-only)</h3><ol class="timeline">${timeline}</ol>`;
  if (!allowed.length) return;
  const fields = () => {
    const a = $("actSel").value;
    let h = "";
    if (a === "assign") {
      h += `<label>Owner (accountable person/role)</label><input id="fOwner" value="${esc(c.owner || actor())}" maxlength="80">`;
      h += `<label>Send to crew</label><select id="fCrew"><option value="">(no crew yet)</option>${crews}</select>`;
      if (c.review_required_at_open) h += `<label>Human review note (required: case flagged review_required)</label><textarea id="fReview" rows="2"></textarea>`;
    }
    if (a === "resolve") h += `<label>Resolution code</label><select id="fRes">${S.meta.resolution_codes.map((r) => `<option>${r}</option>`).join("")}</select>`;
    h += `<label>Note${["escalate", "note", "reopen"].includes(a) ? " (required)" : ""}</label><textarea id="fNote" rows="2"></textarea>`;
    h += `<label>Update next step (optional)</label><input id="fNext" maxlength="300" style="width:100%">`;
    $("actFields").innerHTML = h;
  };
  $("actSel").addEventListener("change", fields);
  fields();
  $("actBtn").addEventListener("click", async () => {
    const a = $("actSel").value;
    const body = { action: a, actor: actor() };
    const v = (id) => ($(id) && $(id).value.trim()) || null;
    body.owner = v("fOwner"); body.crew_id = v("fCrew"); body.review_note = v("fReview");
    body.resolution_code = v("fRes"); body.note = v("fNote"); body.next_step = v("fNext");
    try {
      await api(`/api/cases/${encodeURIComponent(c.case_id)}/actions`, { method: "POST", json: body });
      await loadCases(); await selectCase(c.case_id); await refresh();
    } catch (e) { $("actErr").textContent = e.message; }
  });
}

// ---------------------------------------------------------------------------------------------
async function renderMap() {
  S.dmas = await api("/api/dmas");
  if (!S.context) S.context = await api("/api/context");
  const items = Object.fromEntries((S.queue ? S.queue.items : []).map((i) => [i.dma_id, i]));
  const pts = [];
  S.dmas.forEach((d) => { pts.push([d.centroid_lon, d.centroid_lat]); if (d.boundary) d.boundary.coordinates[0].forEach((p) => pts.push(p)); });
  S.context.critical_sites.forEach((s) => pts.push([s.lon, s.lat]));
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs) - 0.012, Math.max(...xs) + 0.05, Math.min(...ys) - 0.008, Math.max(...ys) + 0.008];
  const kx = Math.cos(((y0 + y1) / 2) * Math.PI / 180);  // equirectangular: shrink longitude by cos(lat)
  const W = 640, H = Math.round(W * (y1 - y0) / ((x1 - x0) * kx));
  const k = Math.max(1, H / 560);  // the SVG is height-capped in CSS; scale marks/labels so they stay legible
  const px = (lon) => ((lon - x0) / (x1 - x0)) * W, py = (lat) => H - ((lat - y0) / (y1 - y0)) * H;
  const color = (b) => ({ high: "var(--high)", medium: "var(--medium)", low: "var(--low)" }[b] || "var(--unknown)");
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="DMA map">`;
  S.dmas.forEach((d) => {
    if (d.boundary) svg += `<polygon points="${d.boundary.coordinates[0].map((p) => `${px(p[0]).toFixed(1)},${py(p[1]).toFixed(1)}`).join(" ")}" fill="none" stroke="var(--accent)" stroke-width="${k}" stroke-dasharray="${4 * k} ${2 * k}"/>`;
  });
  S.context.critical_sites.forEach((s) => { svg += `<rect x="${px(s.lon) - 4 * k}" y="${py(s.lat) - 4 * k}" width="${8 * k}" height="${8 * k}" fill="var(--muted)"><title>${esc(s.site_type)}: ${esc(s.name)}</title></rect>`; });
  S.dmas.forEach((d) => {
    const it = items[d.dma_id];
    const r = (6 + (it ? it.priority_score / 6 : 0)) * k;
    svg += `<g class="dma" data-dma="${esc(d.dma_id)}" style="cursor:pointer"><circle cx="${px(d.centroid_lon)}" cy="${py(d.centroid_lat)}" r="${r}" fill="${color(it && it.confidence_band)}" fill-opacity="0.55" stroke="${it && it.mode === "degraded" ? "var(--medium)" : "var(--ink)"}" stroke-width="${(it && it.mode === "degraded" ? 3 : 1) * k}"/>
      <text x="${px(d.centroid_lon) + r + 3 * k}" y="${py(d.centroid_lat) + 4 * k}" font-size="${11 * k}" fill="var(--ink)">${esc(d.dma_id)}${it ? " #" + it.rank : ""}</text></g>`;
  });
  svg += "</svg>";
  $("map").innerHTML = svg;
  $("map").querySelectorAll("g.dma").forEach((g) => g.addEventListener("click", () => mapSide(g.dataset.dma)));
}

async function mapSide(dma) {
  const d = S.dmas.find((x) => x.dma_id === dma);
  const it = S.queue.items.find((x) => x.dma_id === dma);
  const lm = d.latest_metrics || {};
  const metrics = await api(`/api/dmas/${encodeURIComponent(dma)}/metrics`);
  const recent = metrics.slice(-8).map((m) => `<tr><td>${esc(m.ts.slice(0, 16))}</td><td>${m.night_flow_kl_h}</td><td>${m.inflow_kl ?? "-"}</td><td>${m.metered_consumption_kl}</td><td>${esc((m.data_quality_flags || []).join("|"))}</td><td>${esc(m.origin)}</td></tr>`).join("");
  $("mapSide").innerHTML = `<h2>${esc(dma)} · ${esc(d.name)}</h2>
    <p>${it ? `Rank #${it.rank} · ${badge(it.confidence_band, it.confidence)} · ${esc(it.status_label)}` : ""}</p>
    <dl class="kv"><dt>Population (est.)</dt><dd>${esc(d.population_est)}</dd><dt>Latest values observed</dt><dd>${esc(lm.values_observed_at || "-")}</dd>
    <dt>Effective flags</dt><dd>${esc((lm.data_quality_flags || []).join(", "))}</dd><dt>Flags applied at</dt><dd>${esc(lm.flags_applied_at || "-")}</dd></dl>
    <h3>Recent metrics (origin shows generated vs official)</h3>
    <div class="table-wrap"><table><thead><tr><th>ts</th><th>night flow</th><th>inflow</th><th>metered</th><th>flags</th><th>origin</th></tr></thead><tbody>${recent}</tbody></table></div>
    <button id="mapOpen" class="secondary">Show in queue</button>`;
  $("mapOpen").addEventListener("click", () => selectItem(dma));
}

// ---------------------------------------------------------------------------------------------
async function loadData() {
  const [sc, dq, rp] = await Promise.all([api("/api/scenarios"), api("/api/data-quality"), api("/api/reports")]);
  $("scenarioList").innerHTML = sc.available.map((s) => `<div class="row"><button class="secondary" data-sc="${esc(s.id)}">Apply ${esc(s.id)}</button> <span>${esc(s.description)}</span> <span class="muted small">${esc(s.files.join(", "))}</span></div>`).join("") +
    `<p class="small">Applied: ${esc(sc.applied.map((a) => a.scenario).join(", ") || "none")}</p>`;
  $("scenarioList").querySelectorAll("button[data-sc]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const r = await api(`/api/scenarios/${b.dataset.sc}/apply`, { method: "POST", admin: true });
      $("scenarioOut").hidden = false; $("scenarioOut").textContent = JSON.stringify(r, null, 2);
      await refresh(); await loadData(); await loadCases();
    } catch (e) { $("scenarioOut").hidden = false; $("scenarioOut").textContent = `Error: ${e.message}`; }
  }));
  $("runs").innerHTML = dq.runs.map((r) => `<details ${r.run !== "baseline" ? "open" : ""}><summary>${esc(r.run)} - ${esc(r.status)} · read ${r.totals.rows_read || 0}, accepted ${r.totals.accepted || 0}, updated ${r.totals.updated || 0}, rejected ${r.totals.rejected || 0}, duplicates ${r.totals.duplicates_identical || 0} · all rows accounted: ${r.all_rows_accounted_for}</summary>
    <div class="table-wrap"><table><thead><tr><th>Source</th><th>Origin</th><th>Read</th><th>Acc.</th><th>Upd.</th><th>Rej.</th><th>Dup.</th><th>Warn.</th><th>Reasons</th></tr></thead><tbody>${
      r.sources.map((s) => `<tr><td class="small">${esc(s.file)}</td><td>${esc(s.origin)}</td><td>${s.rows_read}</td><td>${s.accepted}</td><td>${s.updated}</td><td>${s.rejected}</td><td>${s.duplicates_identical}</td><td>${s.rows_with_warnings}</td><td class="small">${esc(JSON.stringify({ ...s.reject_reasons, ...s.warning_reasons }))}</td></tr>`).join("")}</tbody></table></div>
    ${r.rejections.length ? `<pre class="out">${esc(r.rejections.map((x) => JSON.stringify(x)).join("\n"))}</pre>` : ""}</details>`).join("") +
    `<p class="small muted">Generated history: ${esc(JSON.stringify(dq.generated_history))}</p>`;
  $("reportTable").innerHTML = `<thead><tr><th>Report</th><th>ts</th><th>Channel</th><th>Text</th><th>Lang (label→detected)</th><th>Type</th><th>DMA (method)</th><th>Cluster</th><th>Review</th></tr></thead><tbody>${
    rp.reports.map((m) => `<tr><td>${esc(m.report_id)}</td><td class="small">${esc(m.ts)}</td><td>${esc(m.channel)}</td><td lang="bn">${esc(m.text)}</td><td>${esc(m.language_label)}→${esc(m.language_detected)}${m.language_label_mismatch ? ' <span class="flag">mismatch</span>' : ""}</td><td>${esc(m.complaint_types.join(", "))}</td><td>${esc(m.dma_id || "-")} <span class="muted small">${esc(m.mapping_method || "")}</span></td><td class="small">${esc(m.cluster || "")}</td><td class="small">${m.needs_review ? `<span class="flag">${esc(m.review_reason)}</span>` : ""}</td></tr>`).join("")}</tbody>`;
}

function renderRoleToggles(st) {
  $("roleToggles").innerHTML = Object.keys(st.model_versions).filter((r) => r !== "fallback").map((r) => {
    const off = st.disabled_roles.includes(r);
    return `<div class="row"><button class="${off ? "secondary" : "warn"}" data-role="${esc(r)}" data-enable="${off}">${off ? "Re-enable" : "Disable"} ${esc(r)} role</button></div>`;
  }).join("");
  $("roleToggles").querySelectorAll("button[data-role]").forEach((b) => b.addEventListener("click", () =>
    adminCall(`/api/admin/roles/${b.dataset.role}`, { enabled: b.dataset.enable === "true" })));
  $("fusionBtn").textContent = st.fusion_available ? "Simulate model/fusion service down" : "Restore model/fusion service";
  $("fusionBtn").dataset.next = String(!st.fusion_available);
  $("dbBtn").textContent = st.case_db === "ok" ? "Simulate case DB outage" : "Restore case DB";
  $("dbBtn").dataset.next = String(st.case_db !== "ok");
}

async function adminCall(path, json) {
  try {
    const r = await api(path, { method: "POST", json, admin: true });
    $("adminOut").hidden = false; $("adminOut").textContent = JSON.stringify(r, null, 2);
    await refresh(); await loadReady();
  } catch (e) { $("adminOut").hidden = false; $("adminOut").textContent = `Error: ${e.message}`; }
}

async function loadReady() {
  try { $("readyOut").textContent = JSON.stringify(await api("/ready"), null, 2); }
  catch (e) { $("readyOut").textContent = `Not ready: ${e.message}`; }
}

function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === `tab-${name}`));
  if (name === "map") renderMap();
  if (name === "cases") loadCases();
  if (name === "data") loadData();
  if (name === "system") loadReady();
}

document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$("hideMonitor").addEventListener("change", renderQueue);
$("saveToken").addEventListener("click", () => { adminToken = $("adminToken").value.trim(); store("nh_admin", adminToken); $("adminOut").hidden = false; $("adminOut").textContent = "Token set for this browser session."; });
$("fusionBtn").addEventListener("click", (e) => adminCall("/api/admin/fusion", { available: e.target.dataset.next === "true" }));
$("dbBtn").addEventListener("click", (e) => adminCall("/api/admin/case-db", { available: e.target.dataset.next === "true" }));
$("resetBtn").addEventListener("click", async () => {
  try {
    const r = await api(`/api/scenarios/reset?reset_cases=${$("resetCases").checked}`, { method: "POST", admin: true });
    $("scenarioOut").hidden = false; $("scenarioOut").textContent = JSON.stringify(r, null, 2);
    await refresh(); await loadData(); await loadCases();
  } catch (e) { $("scenarioOut").hidden = false; $("scenarioOut").textContent = `Error: ${e.message}`; }
});
$("invalidBtn").addEventListener("click", async () => {
  const r = await api("/api/ingest-test/invalid", { method: "POST" });
  $("invalidOut").hidden = false; $("invalidOut").textContent = JSON.stringify(r.check, null, 2);
});
$("uploadBtn").addEventListener("click", async () => {
  try {
    const r = await api(`/api/ingest/${$("uploadTable").value}`, { method: "POST", body: $("uploadText").value, admin: true, headers: { "Content-Type": "text/csv" } });
    $("uploadOut").hidden = false; $("uploadOut").textContent = JSON.stringify(r, null, 2);
    await refresh();
  } catch (e) { $("uploadOut").hidden = false; $("uploadOut").textContent = `Error: ${e.message}`; }
});
if (adminToken) $("adminToken").value = adminToken;
// Deep links for demos: #dma=DMA-GUL-014, #tab=cases, #case=CASE-0001
const hash = new URLSearchParams(location.hash.slice(1));
refresh().then(() => {
  if (hash.get("dma")) selectItem(hash.get("dma"));
  else if (hash.get("case")) { showTab("cases"); loadCases().then(() => selectCase(hash.get("case"))); }
  else if (hash.get("tab")) showTab(hash.get("tab"));
});
setInterval(refresh, 15000);
