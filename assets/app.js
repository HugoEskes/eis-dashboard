/* EIS open-for-comment dashboard. Reads data/open.json (daily fetch) and
   data/scans.json (keyword scan of the PDFs) and renders a state map plus cards. */
"use strict";

const ATLAS = "https://cdn.jsdelivr.net/npm/us-atlas@3/states-albers-10m.json";
const FIPS = { AL:"01",AK:"02",AZ:"04",AR:"05",CA:"06",CO:"08",CT:"09",DE:"10",DC:"11",FL:"12",
  GA:"13",HI:"15",ID:"16",IL:"17",IN:"18",IA:"19",KS:"20",KY:"21",LA:"22",ME:"23",MD:"24",
  MA:"25",MI:"26",MN:"27",MS:"28",MO:"29",MT:"30",NE:"31",NV:"32",NH:"33",NJ:"34",NM:"35",
  NY:"36",NC:"37",ND:"38",OH:"39",OK:"40",OR:"41",PA:"42",RI:"44",SC:"45",SD:"46",TN:"47",
  TX:"48",UT:"49",VT:"50",VA:"51",WA:"53",WV:"54",WI:"55",WY:"56",AS:"60",GU:"66",MP:"69",
  PR:"72",VI:"78" };
const POSTAL = Object.fromEntries(Object.entries(FIPS).map(([k, v]) => [v, k]));
const NAMES = { AS:"American Samoa", GU:"Guam", MP:"Northern Mariana Islands", PR:"Puerto Rico", VI:"U.S. Virgin Islands" };

const state = { all: [], scans: {}, q: "", stage: "", field: "", sort: "due", where: null };
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[c]));

function today() { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), d.getDate()); }
function parseDate(s) { if (!s) return null; const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); }
function daysLeft(s) { const d = parseDate(s); return d ? Math.round((d - today()) / 864e5) : null; }
function fmtDate(s) { const d = parseDate(s); return d ? d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }) : "—"; }
const totalPages = (e) => e.documents.reduce((a, d) => a + (d.pages || 0), 0);
const isNew = (e) => { const d = parseDate(e.first_seen); return d && (today() - d) / 864e5 <= 7; };

async function load() {
  const [open, scans] = await Promise.all([
    fetch("data/open.json", { cache: "no-cache" }).then((r) => r.json()),
    fetch("data/scans.json", { cache: "no-cache" }).then((r) => (r.ok ? r.json() : {})).catch(() => ({})),
  ]);
  state.all = open.eis;
  state.scans = scans;
  $("updated").textContent = `Last checked: ${new Date(open.updated).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}.`;

  const labels = new Map();
  for (const s of Object.values(scans)) for (const [k, f] of Object.entries(s.fields)) labels.set(k, f.label);
  const sel = $("field");
  [...labels].sort((a, b) => a[1].localeCompare(b[1])).forEach(([k, l]) => sel.add(new Option(l, k)));
  sel.add(new Option("Not scanned yet", "_unscanned"));

  readHash();
  for (const id of ["q", "stage", "field", "sort"]) {
    $(id).addEventListener("input", () => { state[id] = $(id).value; render(); });
  }
  renderStats();
  render();
  drawMap().catch((err) => { $("map").outerHTML = `<p class="empty">Map could not load (${esc(err.message)}).</p>`; });
}

/* Filters survive a reload and can be shared as a link: #state=CA&field=hydrology */
function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  state.where = p.get("state");
  for (const k of ["q", "stage", "field", "sort"]) if (p.get(k)) { state[k] = p.get(k); $(k).value = p.get(k); }
}
function writeHash() {
  const p = new URLSearchParams();
  if (state.where) p.set("state", state.where);
  for (const k of ["q", "stage", "field"]) if (state[k]) p.set(k, state[k]);
  if (state.sort !== "due") p.set("sort", state.sort);
  history.replaceState(null, "", p.toString() ? "#" + p : location.pathname);
}

function matches(e, ignoreWhere = false) {
  if (!ignoreWhere && state.where) {
    if (state.where === "_scope" ? !e.scope.length : !e.map_states.includes(state.where)) return false;
  }
  if (state.stage) {
    if (state.stage === "Supplement" ? !/Supplement|Revised/.test(e.type) : !e.type.startsWith(state.stage) || /Supplement|Revised/.test(e.type)) return false;
  }
  if (state.field) {
    const sc = state.scans[e.ceq];
    if (state.field === "_unscanned" ? sc : !(sc && sc.fields[state.field])) return false;
  }
  if (state.q) {
    const hay = [e.title, e.lead_agency, e.cooperating_agencies, e.contact_name, e.ceq, e.states.join(" "),
      ...e.documents.map((d) => d.name)].join(" ").toLowerCase();
    if (!state.q.toLowerCase().split(/\s+/).every((w) => hay.includes(w))) return false;
  }
  return true;
}

function renderStats() {
  const all = state.all;
  const soon = all.filter((e) => { const d = daysLeft(e.comment_due); return d !== null && d <= 14; }).length;
  const fresh = all.filter(isNew).length;
  const scanned = all.filter((e) => state.scans[e.ceq]).length;
  $("stats").innerHTML = [
    ["Open for comment", all.length], ["Close within 14 days", soon],
    ["New this week", fresh], ["Scanned by field", `${scanned} / ${all.length}`],
  ].map(([t, v]) => `<div><dt>${t}</dt><dd>${v}</dd></div>`).join("");
}

function render() {
  writeHash();
  const list = state.all.filter((e) => matches(e));
  const by = {
    due: (a, b) => (a.comment_due || "9999").localeCompare(b.comment_due || "9999"),
    new: (a, b) => (b.federal_register_date || "").localeCompare(a.federal_register_date || ""),
    pages: (a, b) => totalPages(b) - totalPages(a),
  }[state.sort];
  list.sort(by);

  const act = [];
  if (state.where) {
    const label = state.where === "_scope" ? "National / regional" : stateName(state.where);
    act.push(`<button class="chip on" data-clear="where">${esc(label)} ✕</button>`);
  }
  $("active").innerHTML = `<span>${list.length} of ${state.all.length} shown</span>` + act.join("");
  $("active").querySelectorAll("[data-clear]").forEach((b) => b.addEventListener("click", () => { state.where = null; render(); }));

  $("cards").innerHTML = list.length ? list.map(card).join("") : `<li class="empty">No open EISs match these filters.</li>`;
  updateMap();
}

function card(e) {
  const d = daysLeft(e.comment_due);
  const cls = d === null ? "" : d <= 7 ? "urgent" : d <= 14 ? "soon" : "";
  const when = d === null ? "Deadline not stated" : d < 0 ? "Closed" : d === 0 ? "Closes today" : `${d} day${d === 1 ? "" : "s"} left`;
  const places = e.map_states.map(stateName).concat(e.scope).join(", ") || e.state_raw;
  const sc = state.scans[e.ceq];
  const pages = totalPages(e);

  const tags = sc
    ? (Object.keys(sc.fields).length
        ? Object.entries(sc.fields).map(([k, f]) => `<span class="tag" title="${f.hits} matches on ${f.pages_with_hits} pages">${esc(f.label)}</span>`).join("")
        : `<span class="tag dim">Scanned: no field stood out</span>`)
    : `<span class="tag dim">Not scanned yet</span>`;

  const docs = e.documents.map((x) => `<li>${esc(x.name)} <span class="num">${x.pages ? x.pages + " pp" : ""}${x.mb ? ", " + x.mb + " MB" : ""}</span></li>`).join("");
  const fields = sc ? Object.values(sc.fields).map((f) => `
      <div class="field"><b>${esc(f.label)}</b> <span class="num">${f.hits} matches on ${f.pages_with_hits} pages</span><br>
        <span class="num">Top terms:</span> ${f.top_terms.map(([t, n]) => `${esc(t)} (${n})`).join(", ")}<br>
        <span class="num">Densest pages:</span> ${f.top_pages.slice(0, 6).map((p) => `${esc(shortDoc(p.doc))} p.${p.page}`).join("; ")}
        ${f.snippets.map((s) => `<q>${esc(s.text)} <span class="num">(${esc(shortDoc(s.doc))} p.${s.page})</span></q>`).join("")}
      </div>`).join("") : "";
  const ocr = sc && sc.pages_without_text ? `<p class="num">${sc.pages_without_text} of ${sc.pages} pages had no readable text (scanned images), so they were not searched.</p>` : "";

  return `<li class="card">
    <div class="card-head">
      <h2><a href="${esc(e.epa_url)}" target="_blank" rel="noopener">${esc(e.title)}</a></h2>
      <div class="due ${cls}"><b>${when}</b>${e.comment_due ? "due " + fmtDate(e.comment_due) : ""}</div>
    </div>
    <p class="meta">${isNew(e) ? '<span class="new">New</span> · ' : ""}${esc(e.type)} · ${esc(e.lead_agency)} · ${esc(places)}</p>
    <div class="tags">${tags}</div>
    <details>
      <summary>${e.documents.length} document${e.documents.length === 1 ? "" : "s"}${pages ? `, ${pages.toLocaleString()} pages` : ""}${sc ? " · field details" : ""}</summary>
      <h3>Key dates and contact</h3>
      <ul>
        <li>Federal Register notice: ${fmtDate(e.federal_register_date)}</li>
        <li>Comments due: <b>${fmtDate(e.comment_due)}</b></li>
        ${e.amended_notice ? `<li>Amended notice${e.amended_notice_date ? " (" + fmtDate(e.amended_notice_date) + ")" : ""}: ${esc(e.amended_notice)}</li>` : ""}
        ${e.contact_name ? `<li>Agency contact: ${esc(e.contact_name)}${e.contact_phone ? ", " + esc(e.contact_phone) : ""}</li>` : ""}
        ${e.cooperating_agencies ? `<li>Cooperating agencies: ${esc(e.cooperating_agencies)}</li>` : ""}
        <li>CEQ number ${esc(e.ceq)} · <a href="${esc(e.epa_url)}" target="_blank" rel="noopener">EPA page with the PDFs</a></li>
      </ul>
      ${fields ? `<h3>Where each field comes up</h3>${fields}${ocr}` : ""}
      <h3>Documents</h3>
      <ul>${docs || "<li>No documents listed yet.</li>"}</ul>
    </details>
  </li>`;
}

const shortDoc = (s) => (s.length > 38 ? s.slice(0, 35) + "…" : s);
let geoNames = {};
const stateName = (p) => geoNames[p] || NAMES[p] || p;

/* ---------- map ---------- */
let mapSel = null, color = null;

function countsFor() {
  const c = {};
  for (const e of state.all) if (matches(e, true)) for (const s of e.map_states) c[s] = (c[s] || 0) + 1;
  return c;
}

async function drawMap() {
  const us = await fetch(ATLAS).then((r) => { if (!r.ok) throw new Error("map data " + r.status); return r.json(); });
  const states = topojson.feature(us, us.objects.states).features;
  for (const f of states) geoNames[POSTAL[f.id]] = f.properties.name;
  const svg = d3.select("#map").attr("viewBox", "0 0 975 610");
  const path = d3.geoPath();
  const tip = $("tip");

  mapSel = svg.append("g").selectAll("path").data(states).join("path")
    .attr("class", "state").attr("d", path)
    .on("mousemove", (ev, f) => {
      const p = POSTAL[f.id], n = countsFor()[p] || 0;
      tip.hidden = false;
      tip.textContent = `${f.properties.name}: ${n} open EIS${n === 1 ? "" : "s"}`;
      const box = $("map").parentElement.getBoundingClientRect();
      tip.style.left = Math.min(ev.clientX - box.left + 12, box.width - 180) + "px";
      tip.style.top = ev.clientY - box.top + 12 + "px";
    })
    .on("mouseleave", () => (tip.hidden = true))
    .on("click", (ev, f) => {
      const p = POSTAL[f.id];
      if (!countsFor()[p]) return;
      state.where = state.where === p ? null : p;
      render();
    });
  svg.append("path").datum(topojson.mesh(us, us.objects.states, (a, b) => a !== b))
    .attr("fill", "none").attr("stroke", "var(--map-stroke)").attr("stroke-width", 0.8).attr("d", path);
  svg.append("g").attr("id", "counts");
  svg.node().__path = path;
  svg.node().__states = states;
  updateMap();
  render();  // state names are known now
}

function updateMap() {
  const counts = countsFor();
  const max = Math.max(1, ...Object.values(counts));
  color = d3.scaleSequential([0, max], (t) => d3.interpolateBlues(0.25 + 0.7 * t));

  // non-map EISs (national, regional, territories not drawn) as chips
  const scoped = state.all.filter((e) => matches(e, true) && e.scope.length).length;
  $("scope").innerHTML = scoped
    ? `<button class="chip ${state.where === "_scope" ? "on" : ""}" id="scopeBtn">National / regional / programmatic: ${scoped}</button>` : "";
  if (scoped) $("scopeBtn").addEventListener("click", () => { state.where = state.where === "_scope" ? null : "_scope"; render(); });

  if (!mapSel) return;
  mapSel
    .classed("zero", (f) => !counts[POSTAL[f.id]])
    .classed("sel", (f) => POSTAL[f.id] === state.where)
    .attr("fill", (f) => (counts[POSTAL[f.id]] ? color(counts[POSTAL[f.id]]) : "var(--map-empty)"));

  const svg = $("map"), path = svg.__path;
  d3.select("#counts").selectAll("text")
    .data(svg.__states.filter((f) => counts[POSTAL[f.id]] && path.area(f) > 900), (f) => f.id)
    .join("text").attr("class", "count")
    .attr("transform", (f) => `translate(${path.centroid(f)})`).attr("dy", "0.35em")
    .text((f) => counts[POSTAL[f.id]]);

  const steps = Array.from(new Set([1, Math.ceil(max / 2), max])).sort((a, b) => a - b);
  $("legend").innerHTML = `<span>Open EISs:</span>` +
    steps.map((v) => `<span class="sw" style="background:${color(v)}"></span><span>${v}</span>`).join("") +
    `<span class="sw" style="background:var(--map-empty);margin-left:8px"></span><span>none</span>`;
}

load().catch((err) => {
  $("cards").innerHTML = `<li class="empty">Could not load the data (${esc(err.message)}).</li>`;
});
