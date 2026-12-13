// Subnet Sentinel — static client. Everything rendered here comes from the
// snapshot JSON written by `sentinel snapshot` (chain reads only).

const SEVS = ["critical", "high", "medium", "low", "info"];
const CHAIN_WS = "wss://entrypoint-finney.opentensor.ai:443";

const state = {
  base: "./data/",
  overview: null,
  anomalies: [],
  sort: "score",
  asc: false,
  grade: "all",
  sev: "all",
  query: "",
};

const $ = (sel) => document.querySelector(sel);
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const fmtInt = (n) => (n == null ? "—" : Number(n).toLocaleString("en-US", { maximumFractionDigits: 0 }));
const fmtUsd = (n) => {
  if (n == null || !isFinite(n)) return "—";
  const a = Math.abs(n);
  if (a >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
  if (a >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
  if (a >= 1e3) return `$${(n / 1e3).toFixed(1)}K`;
  return `$${n.toFixed(0)}`;
};
const fmtPct = (x, d = 1) => (x == null || !isFinite(x) ? "—" : `${(x * 100).toFixed(d)}%`);
const fmtTao = (x, d = 4) => (x == null ? "—" : Number(x).toFixed(d));
const shortHk = (h) => (h || "").slice(0, 8);
const ago = (iso) => {
  if (!iso) return "—";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 90) return `${Math.round(s)}s ago`;
  if (s < 5400) return `${Math.round(s / 60)}m ago`;
  if (s < 172800) return `${(s / 3600).toFixed(1)}h ago`;
  return `${(s / 86400).toFixed(1)}d ago`;
};

// ---------------------------------------------------------------- data
async function loadJSON(path) {
  const res = await fetch(state.base + path, { cache: "no-store" });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res.json();
}

async function boot() {
  try {
    state.overview = await loadJSON("overview.json");
  } catch (err) {
    // A mirror host (e.g. GitHub Pages) keeps the data in a separate branch.
    try {
      const cfg = await (await fetch("./config.json", { cache: "no-store" })).json();
      if (cfg && cfg.data) {
        state.base = cfg.data;
        state.overview = await loadJSON("overview.json");
      }
    } catch (e) {
      console.error(e);
    }
  }
  if (!state.overview) {
    $("#kpis").innerHTML = `<div class="panel"><p class="loading">No snapshot loaded. Run <code>sentinel snapshot --out data</code>, or open this page through a host that serves <code>data/overview.json</code>.</p></div>`;
    return;
  }
  const o = state.overview;
  $("#block").textContent = fmtInt(o.block);
  $("#tao").textContent = `$${(o.tao_usd || 0).toFixed(2)}`;
  $("#age").textContent = ago(o.generated_at);
  setInterval(() => ($("#age").textContent = ago(o.generated_at)), 15000);
  renderKpis(o);
  renderWeights();
  renderTable();
  try {
    state.anomalies = (await loadJSON("anomalies.json")).items;
  } catch {
    state.anomalies = o.subnets.flatMap((s) => (s.anomalies ? [] : []));
  }
  renderFeed();
  route();
}

// ---------------------------------------------------------------- fleet
function renderKpis(o) {
  const n = o.network;
  const risk = o.subnets.filter((s) => s.score < 50).length;
  const cards = [
    { label: "subnets", value: n.subnets, sub: `${n.started_subnets} started` },
    { label: "UIDs active", value: fmtInt(n.active_uids), sub: `${fmtPct(n.active_uids / Math.max(1, n.total_uids))} of ${fmtInt(n.total_uids)}` },
    { label: "validators", value: fmtInt(n.validators), sub: `${fmtInt(n.mirrored_validators)} UIDs in mirror clusters` },
    { label: "emission", value: fmtUsd(n.emission_usd_day), sub: "per day, paid alpha × spot" },
    { label: "stake", value: fmtUsd(n.stake_usd), sub: "alpha stake at spot" },
    { label: "median health", value: n.median_score.toFixed(1), sub: `${risk} subnets under 50`, cls: risk > 0 ? "warn" : "good" },
  ];
  $("#kpis").innerHTML = cards
    .map(
      (c) => `<div class="kpi ${c.cls || ""}">
        <div class="label">${c.label}</div>
        <div class="value">${esc(c.value)}</div>
        <div class="sub">${esc(c.sub)}</div>
      </div>`
    )
    .join("");
}

const WEIGHTS = [
  ["liveness", "Active-UID share vs network p75", 25],
  ["reward_reach", "UIDs paid last epoch vs network p75", 20],
  ["decentralisation", "1 − normalised validator-stake HHI", 20],
  ["freshness", "Permitted validators inside the cutoff", 15],
  ["economics", "Priced + emitting + below burn ceiling", 20],
];

function renderWeights() {
  $("#weights").innerHTML = WEIGHTS.map(
    ([key, desc, pct]) => `<div class="wrow"><span title="${esc(desc)}">${esc(key)}</span>
      <span class="track"><i style="width:${pct}%"></i></span>
      <span class="pct">${pct}%</span></div>`
  ).join("");
}

function rows() {
  const q = state.query.trim().toLowerCase();
  let list = state.overview.subnets.slice();
  if (state.grade === "risk") list = list.filter((s) => s.score < 50);
  else if (state.grade !== "all") list = list.filter((s) => (state.grade === "D/F" ? s.grade === "D" || s.grade === "F" : s.grade === state.grade));
  if (q) list = list.filter((s) => s.name.toLowerCase().includes(q) || String(s.netuid) === q);
  const key = state.sort;
  list.sort((a, b) => {
    const av = a[key] ?? 0;
    const bv = b[key] ?? 0;
    if (typeof av === "string") return state.asc ? av.localeCompare(bv) : bv.localeCompare(av);
    return state.asc ? av - bv : bv - av;
  });
  return list;
}

function renderTable() {
  const list = rows();
  const body = $("#fleet-table tbody");
  body.innerHTML = list
    .map(
      (s) => `<tr data-netuid="${s.netuid}">
        <td class="num"><span class="net">${s.netuid}</span></td>
        <td class="name" title="${esc(s.name)}">${esc(s.name)}</td>
        <td class="num"><div class="score-cell"><span class="score-bar"><i style="width:${Math.max(2, s.score)}%"></i></span><span>${s.score.toFixed(1)}</span><span class="grade ${s.grade}">${s.grade}</span></div></td>
        <td class="num">${fmtPct(s.active_share)}</td>
        <td class="num">${s.validators}</td>
        <td class="num">${(s.consensus_weighted || 0).toFixed(3)}</td>
        <td class="num">${fmtUsd(s.emission_usd_day)}</td>
        <td class="num">${fmtUsd(s.stake_usd)}</td>
        <td class="num">${s.anomalies ? `<span class="sev-pill sev-${s.worst}">${s.anomalies}</span>` : `<span style="color:var(--dim)">0</span>`}</td>
      </tr>`
    )
    .join("");
  $("#fleet-foot").textContent = `${list.length} of ${state.overview.subnets.length} subnets · sorted by ${state.sort}${state.asc ? " ↑" : " ↓"} · snapshot block ${fmtInt(state.overview.block)} in ${state.overview.collect_seconds}s`;
  body.querySelectorAll("tr").forEach((tr) =>
    tr.addEventListener("click", () => {
      location.hash = `#/subnet/${tr.dataset.netuid}`;
    })
  );
}

function renderFeed() {
  const counts = {};
  for (const f of state.anomalies) counts[f.severity] = (counts[f.severity] || 0) + 1;
  $("#sev-filter").innerHTML =
    `<button class="chip ${state.sev === "all" ? "on" : ""}" data-sev="all">all ${state.anomalies.length}</button>` +
    SEVS.filter((s) => counts[s]).map((s) => `<button class="chip ${state.sev === s ? "on" : ""}" data-sev="${s}">${s} ${counts[s]}</button>`).join("");

  const list = state.anomalies.filter((f) => state.sev === "all" || f.severity === state.sev).slice(0, 40);
  $("#feed").innerHTML = list
    .map(
      (f) => `<div class="finding ${f.severity}" data-netuid="${f.netuid}">
        <div class="fh"><b>${esc(f.title)}</b><span class="m">#${f.netuid} ${esc(f.name).slice(0, 16)}</span></div>
        <p>${esc(f.detail)}</p>
      </div>`
    )
    .join("") || `<p class="loading">Nothing at this severity.</p>`;
  $("#feed").querySelectorAll(".finding").forEach((el) => el.addEventListener("click", () => (location.hash = `#/subnet/${el.dataset.netuid}`)));
}

// ---------------------------------------------------------------- detail
async function openDetail(netuid) {
  const fleet = $("#fleet");
  const detail = $("#detail");
  fleet.hidden = true;
  detail.hidden = false;
  detail.innerHTML = `<p class="loading">loading subnet ${esc(netuid)}…</p>`;
  let d;
  try {
    d = await loadJSON(`subnets/${netuid}.json`);
  } catch (e) {
    detail.innerHTML = `<button class="back">← back</button><p class="loading">Could not load subnet ${esc(netuid)}: ${esc(e.message)}</p>`;
    detail.querySelector(".back").onclick = () => (location.hash = "");
    return;
  }
  const h = d.health;
  const comps = [["liveness", 25], ["reward_reach", 20], ["decentralisation", 20], ["freshness", 15], ["economics", 20]];
  const series = d.series?.score || [];
  const links = [
    d.identity?.url ? `<a href="${esc(d.identity.url)}" target="_blank" rel="noopener">website ↗</a>` : "",
    d.identity?.github ? `<a href="${esc(d.identity.github)}" target="_blank" rel="noopener">github ↗</a>` : "",
    `<a href="https://taostats.io/subnets/${d.netuid}" target="_blank" rel="noopener">taostats ↗</a>`,
  ]
    .filter(Boolean)
    .join("");

  const findings = d.anomalies.length
    ? d.anomalies
        .map(
          (f) => `<div class="finding-detail">
            <span class="sev-pill sev-${f.severity}">${f.severity}</span>
            <h4 style="display:inline-block;margin-left:8px">${esc(f.title)}</h4>
            <p>${esc(f.detail)}</p>
            <div class="evidence">${Object.entries(f.evidence || {})
              .map(([k, v]) => `<div title="${esc(evidenceText(v))}">${esc(k)}<b>${esc(evidenceText(v))}</b></div>`)
              .join("")}</div>
          </div>`
        )
        .join("")
    : `<p class="loading">No rule fires on this subnet at this block.</p>`;

  const vals = (d.validators_detail || [])
    .slice(0, 14)
    .map(
      (v) => `<tr>
        <td class="num">${v.uid}</td>
        <td><span title="${esc(v.hotkey)}">${esc(shortHk(v.hotkey))}…</span></td>
        <td class="num">${fmtInt(v.stake_alpha)} α</td>
        <td><span class="bar"><i style="width:${Math.min(100, v.stake_share * 100)}%"></i></span> <span style="color:var(--muted);font-family:var(--mono);font-size:11px">${fmtPct(v.stake_share)}</span></td>
        <td class="num">${(v.consensus || 0).toFixed(3)}</td>
        <td class="num">${v.lag == null ? "—" : fmtInt(v.lag)}</td>
        <td style="color:${v.active ? "var(--accent)" : "var(--dim)"}">${v.active ? "live" : "idle"}</td>
      </tr>`
    )
    .join("");

  const clusters = (d.mirroring?.clusters || [])
    .map(
      (c) => `<div class="cluster">
        <div class="ch"><span>${c.size} validators · cos ≥ 0.995${c.mean_similarity ? ` · mean ${c.mean_similarity}` : ""}</span><span>${c.targets} weight targets</span></div>
        <div class="uids">UIDs ${c.uids.join(", ")}</div>
      </div>`
    )
    .join("") || `<p class="loading" style="padding:0">No near-identical weight rows (${d.mirroring?.validators_measured ?? 0} validators measured).</p>`;

  const miners = (d.miners_detail || [])
    .slice(0, 8)
    .map(
      (m) => `<tr><td class="num">${m.uid}</td><td><span title="${esc(m.hotkey)}">${esc(shortHk(m.hotkey))}…</span></td>
      <td class="num">${m.emission_alpha.toFixed(4)} α</td><td class="num">${m.incentive.toFixed(3)}</td>
      <td style="color:${m.active ? "var(--accent)" : "var(--dim)"}">${m.active ? "live" : "idle"}</td></tr>`
    )
    .join("");

  detail.innerHTML = `
    <button class="back">← all subnets</button>
    <div class="dhead">
      <div>
        <h2>${esc(d.name)}</h2>
        <div class="sub">netuid ${d.netuid} · ${esc(d.state || "unknown")} · ${d.symbol ? esc(d.symbol) : "α"} · block ${fmtInt(d.block)}</div>
        <div class="links">${links}</div>
        ${d.identity?.description ? `<p class="desc">${esc(d.identity.description)}</p>` : ""}
      </div>
      <div class="ring" style="background:conic-gradient(var(--accent) ${h.score * 3.6}deg, var(--line) 0deg)">
        <div class="in"><b>${h.score}</b><span>${h.grade}</span></div>
      </div>
    </div>

    <section class="dgrid">
      <div class="kpi"><div class="label">active UIDs</div><div class="value">${d.active_uids}/${d.num_uids}</div><div class="sub">${fmtPct(d.active_share)} · cutoff ${fmtInt(d.activity_cutoff)}</div></div>
      <div class="kpi"><div class="label">validators</div><div class="value">${d.validators}</div><div class="sub">top holds ${fmtPct(d.top_validator_share)} · HHI ${d.validator_stake_hhi.toFixed(2)}</div></div>
      <div class="kpi"><div class="label">emission</div><div class="value">${fmtUsd(d.emission_usd_day)}</div><div class="sub">per day · ${d.emission_alpha_block.toFixed(3)} α/block</div></div>
      <div class="kpi"><div class="label">stake</div><div class="value">${fmtUsd(d.stake_usd)}</div><div class="sub">${fmtInt(d.stake_alpha)} α · price ${fmtTao(d.price_tao, 6)} TAO</div></div>
    </section>

    <div class="dcols">
      <div class="stack">
        <div class="panel">
          <div class="panel-head"><h2>Score components</h2><span style="color:var(--dim);font-family:var(--mono);font-size:11px">weighted sum · ${h.score}</span></div>
          <div class="comp">
            ${comps
              .map(
                ([k, w]) => `<div class="wrow"><span>${k}</span><span class="track"><i style="width:${h.components[k]}%"></i></span><span class="pct">${h.components[k]}</span></div>`
              )
              .join("")}
          </div>
          <div style="margin-top:12px">
            <svg class="spark" viewBox="0 0 300 74" preserveAspectRatio="none">${sparkline(series)}</svg>
            <div style="color:var(--dim);font-size:11px;font-family:var(--mono)">health score, last ${series.length} snapshot${series.length === 1 ? "" : "s"}</div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-head"><h2>Findings</h2><span style="color:var(--dim);font-family:var(--mono);font-size:11px">${d.anomalies.length} at this block</span></div>
          ${findings}
        </div>
      </div>

      <div class="stack">
        <div class="panel">
          <div class="panel-head"><h2>Validators by stake</h2></div>
          <table class="dtable"><thead><tr><th class="num">uid</th><th>hotkey</th><th class="num">stake</th><th>share</th><th class="num">cons</th><th class="num">lag</th><th></th></tr></thead><tbody>${vals}</tbody></table>
        </div>
        <div class="panel">
          <div class="panel-head"><h2>Weight mirroring</h2><span style="color:var(--dim);font-family:var(--mono);font-size:11px">${d.mirroring?.mirrored_validators ?? 0}/${d.mirroring?.validators_measured ?? 0} mirrored</span></div>
          ${clusters}
        </div>
        <div class="panel">
          <div class="panel-head"><h2>Top earners (miners)</h2></div>
          <table class="dtable"><thead><tr><th class="num">uid</th><th>hotkey</th><th class="num">emission</th><th class="num">incentive</th><th></th></tr></thead><tbody>${miners}</tbody></table>
        </div>
      </div>
    </div>
    <p class="api-note">This page is one JSON file: <code>GET /api/subnets/${d.netuid}.json</code> · same data from a terminal: <code>sentinel show ${d.netuid}</code></p>`;
  detail.querySelector(".back").onclick = () => (location.hash = "");
  window.scrollTo({ top: 0 });
}

function evidenceText(v) {
  if (v === null || v === undefined) return "—";
  if (Array.isArray(v)) {
    if (!v.length) return "none";
    if (typeof v[0] === "object") {
      const c = v[0];
      if (c.uids) return `${v.length} cluster${v.length > 1 ? "s" : ""} · largest ${c.size} uids (${c.uids.slice(0, 6).join(", ")}${c.uids.length > 6 ? "…" : ""})`;
      return `${v.length} items`;
    }
    return v.slice(0, 8).join(", ") + (v.length > 8 ? "…" : "");
  }
  if (typeof v === "object") return Object.entries(v).map(([k, x]) => `${k}: ${evidenceText(x)}`).join(" · ");
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("en-US") : v.toFixed(4);
  return String(v);
}

function sparkline(values) {
  if (!values || values.length === 0) return `<text x="4" y="40" fill="#5d6875" font-size="10">no history yet</text>`;
  if (values.length === 1) return `<circle cx="150" cy="37" r="3" fill="#7cfc9b"/><text x="160" y="41" fill="#5d6875" font-size="10">collecting history…</text>`;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => {
    const x = (i / (values.length - 1)) * 300;
    const y = 68 - ((v - min) / span) * 62;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  return `<polyline points="${pts.join(" ")}" fill="none" stroke="#7cfc9b" stroke-width="1.6"/>
    <polygon points="0,74 ${pts.join(" ")} 300,74" fill="url(#g)" opacity="0.18"/>
    <defs><linearGradient id="g" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#7cfc9b"/><stop offset="1" stop-color="#7cfc9b" stop-opacity="0"/></linearGradient></defs>`;
}

// ---------------------------------------------------------------- router
function route() {
  const m = location.hash.match(/^#\/subnet\/(\d+)/);
  if (m) {
    openDetail(Number(m[1]));
  } else {
    $("#detail").hidden = true;
    $("#detail").innerHTML = "";
    $("#fleet").hidden = false;
  }
}

// ---------------------------------------------------------------- live chain
function liveBlock() {
  const dot = $("#live-dot");
  const label = $("#live-label");
  let ws;
  let backoff = 2000;
  const connect = () => {
    try {
      ws = new WebSocket(CHAIN_WS);
    } catch {
      label.textContent = "live: offline";
      return;
    }
    ws.onopen = () => {
      dot.className = "dot on";
      label.textContent = "live chain";
      backoff = 2000;
      ws.send(JSON.stringify({ id: 1, jsonrpc: "2.0", method: "chain_getHeader", params: [] }));
      setTimeout(() => ws.readyState === 1 && ws.close(), 25000);
    };
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.result?.number) {
          const n = parseInt(msg.result.number, 16);
          const snap = state.overview?.block || 0;
          $("#block").textContent = `${fmtInt(n)}${snap ? ` (+${Math.max(0, n - snap)})` : ""}`;
        }
      } catch {}
    };
    ws.onclose = () => {
      dot.className = "dot off";
      label.textContent = "live: reconnecting";
      setTimeout(connect, backoff);
      backoff = Math.min(backoff * 2, 60000);
    };
    ws.onerror = () => ws.close();
  };
  connect();
}

// ---------------------------------------------------------------- wiring
$("#search").addEventListener("input", (e) => {
  state.query = e.target.value;
  renderTable();
});
$("#grade-filter").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  state.grade = b.dataset.grade;
  $("#grade-filter").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  renderTable();
});
$("#sev-filter").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  state.sev = b.dataset.sev;
  renderFeed();
});
$("#fleet-table").querySelectorAll("thead th").forEach((th) =>
  th.addEventListener("click", () => {
    const k = th.dataset.sort;
    if (!k) return;
    if (state.sort === k) state.asc = !state.asc;
    else {
      state.sort = k;
      state.asc = k === "netuid" || k === "name";
    }
    renderTable();
  })
);
window.addEventListener("hashchange", route);

boot();
liveBlock();
