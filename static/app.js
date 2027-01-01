"use strict";
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const CLOSE_UP = 17, EDGE = 34;

const link = (href, text) => /^https?:\/\//.test(href || "") ? el("a", { href, target: "_blank", rel: "noopener noreferrer" }, text) : null;

const map = L.map("map", { zoomSnap: 0.25, zoomDelta: 1, wheelPxPerZoomLevel: 90, maxBoundsViscosity: 1, zoomControl: false }).setView([51.1, 10.4], 6);
L.control.zoom({ position: "bottomright" }).addTo(map);
L.tileLayer("tiles/{z}/{x}/{y}.png", { maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>' }).addTo(map);
map.attributionControl.setPrefix(false);

const pins = L.layerGroup().addTo(map);
let area = null, bounds = null, companies = [], markers = new Map(), current = null, searchId = null, place = null, ticket = 0, ranked = false;

async function api(path, options) {
  let r;
  try { r = await fetch(path, options); } catch { throw new Error("The app is not answering. Check that it is still running in the terminal."); }
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Something went wrong. Check the terminal for details.");
  return body;
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

/* ---------- map limits ---------- */
/* The part of the map that the floating panels cover. Everything is centred in the free part. */
function covered() {
  const wide = innerWidth > 820;
  return { left: wide ? $("panel").getBoundingClientRect().right : 0, top: wide ? 106 : 70, right: wide && !$("company").hidden ? innerWidth - $("company").getBoundingClientRect().left : 0 };
}
const shift = () => { const c = covered(); return L.point(c.left / 2, c.top / 2); };
const centred = (latlng, zoom) => map.unproject(map.project(latlng, zoom).subtract(shift()).add([covered().right / 2, 0]), zoom);
/* The furthest zoom-out is exactly the view that holds all companies. */
function lockToCompanies(move) {
  if (!bounds) return;
  map.setMaxBounds(null);
  map.setMinZoom(0);
  const zoom = Math.min(map.getBoundsZoom(bounds, false, L.point(covered().left + 2 * EDGE, covered().top + 2 * EDGE)), 16);
  const centre = map.project(bounds.getSouthWest(), zoom).add(map.project(bounds.getNorthEast(), zoom)).divideBy(2).subtract(shift());
  const half = map.getSize().divideBy(2);
  const limit = L.latLngBounds(map.unproject(centre.subtract(half), zoom), map.unproject(centre.add(half), zoom));
  if (move) map.setView(map.unproject(centre, zoom), zoom, { animate: false });
  map.setMinZoom(zoom);
  map.setMaxBounds(limit);
  updateShowAll();
}
function unlock() { bounds = null; map.setMaxBounds(null); map.setMinZoom(5); }
new ResizeObserver(() => { map.invalidateSize({ animate: false }); lockToCompanies(current === null); }).observe($("map"));
function updateShowAll() { $("showall").hidden = !bounds || map.getZoom() <= map.getMinZoom() + 0.01; }
map.on("zoomend moveend", updateShowAll);

/* ---------- selecting ---------- */
/* The address holds the search and the open company, so a reload or the way back from the CRM ends at the same place. */
function remember() {
  const hash = `#${searchId}${current === null ? "" : "/" + current}`;
  history.replaceState(null, "", hash);
  try { sessionStorage.setItem("map", hash); } catch { /* not important */ }
}
function plate(c, size) {
  const p = el("span", { className: `plate ${c.tier}` }, String(c.rank));
  p.style.setProperty("--score", c.score); p.style.setProperty("--size", size + "px");
  return p;
}
function select(rank, from) {
  if (desk.phone && rank !== current) { $("pick").value = current ?? ""; return toast("End the call first.", true); }
  if (current !== null) markers.get(current)?.getElement()?.classList.remove("on");
  current = rank;
  $("pick").value = rank ?? "";
  for (const b of $("list").querySelectorAll("button")) b.setAttribute("aria-current", String(Number(b.dataset.rank) === rank));
  const c = companies.find((x) => x.rank === rank);
  $("company").hidden = !c;
  document.body.classList.toggle("has-company", !!c);
  remember();
  if (!c) { clearTimeout(poll); reachTicket++; desk.company = null; map.closePopup(); return; }
  const m = markers.get(rank);
  m.getElement()?.classList.add("on");
  showCard(c);
  loadReach();
  if (innerWidth <= 820) scrollTo({ top: 0, behavior: calm ? "auto" : "smooth" });
  else if (from !== "list") $("list").querySelector(`[data-rank="${rank}"]`)?.scrollIntoView({ block: "nearest" });
  map.closePopup();
  const target = m.getLatLng();
  const open = () => { if (current === rank) m.openPopup(); };
  const centre = centred(target, CLOSE_UP);
  if (map.getZoom() === CLOSE_UP && map.getCenter().distanceTo(centre) < 5) return open();
  map.once("moveend", open);
  calm ? map.setView(centre, CLOSE_UP, { animate: false }) : map.flyTo(centre, CLOSE_UP, { duration: 1.1 });
}
$("pick").onchange = (e) => e.target.value ? select(Number(e.target.value), "pick") : showAll();
function showAll() { select(null); if (current === null) lockToCompanies(true); }
$("showall").onclick = showAll;

/* ---------- company panel: description first, then how to reach them ---------- */
function showCard(c) {
  const tag = (t) => el("span", { className: "tag" }, t);
  const moved = c.first_rank - c.rank;
  const facts = el("dl"), more = el("dl");
  let into = facts;
  const row = (k, ...v) => into.append(el("dt", {}, k), el("dd", {}, ...v));
  row("Employees", c.employees ? c.employees.toLocaleString("en-GB") + " company-wide" : "Not public", tag(c.employees ? c.employees_source : "unknown"));
  row("Canteen", c.canteen.value, c.canteen.status === "unknown" ? "" : tag(c.canteen.status));
  row("Contact", c.decision_maker ? `${c.decision_maker.name}, ${c.decision_maker.role}` : "Not found", c.decision_maker ? tag("legal notice") : "");
  into = more;
  if (c.open_jobs) row("Hiring", `${c.open_jobs} current office job${c.open_jobs > 1 ? "s" : ""} nearby`);
  row("Address", c.address || "Position from the map", ["mapped", undefined].includes(c.location_type) ? "" : tag(c.location_type));
  if (c.register) row("Register", `${c.register.name}, seat in ${c.register.city}`, tag("LEI register"));
  if (c.reliability) row("Data", `${{ high: "High", medium: "Medium", low: "Low" }[c.reliability]} reliability`, tag(`${c.confirmed_by.length} source${c.confirmed_by.length === 1 ? "" : "s"}`));
  const checks = c.checks?.length ? [el("h4", {}, "Rechecked before showing"), el("ul", { className: "checks" }, ...c.checks.map((k) => el("li", { className: k.ok ? "" : "bad" }, `${k.fact}: ${k.text}`)))] : [];
  const signals = c.signals.map((s) => el("div", { className: "factor" }, el("div", {}, s.label), el("span", {}, `“${s.evidence}” `), link(s.url, "source")));
  const score = c.breakdown.map((b) => {
    const fill = el("i"); fill.style.width = (100 * b.points / b.max) + "%";
    return el("div", { className: "factor" }, el("div", {}, el("span", { style: "color:inherit" }, b.factor), `${b.points} / ${b.max}`), el("div", { className: "bar" }, fill), el("span", {}, b.why));
  });
  const ai = [];
  if (c.ai_weight) {
    const fill = el("i"); fill.style.width = c.ai_fit + "%";
    ai.push(el("h4", {}, `AI fit score (${Math.round(c.ai_weight * 100)}% of the total)`), el("div", { className: "factor" },
      el("div", {}, el("span", { style: "color:inherit" }, "Fit"), `${c.ai_fit} / 100`), el("div", { className: "bar" }, fill), el("span", {}, c.ai_reason)));
  }
  const movement = moved > 0 ? `up ${moved} after research` : moved < 0 ? `down ${-moved} after research` : "unchanged after research";
  const close = el("button", { type: "button", className: "close", ariaLabel: "Close", title: "Close" }, "×");
  close.onclick = () => { if (!desk.phone) select(null); else toast("End the call first.", true); };
  $("company").replaceChildren(
    el("div", { className: "top" }, plate(c, 50), el("div", {}, el("h3", {}, c.name), el("small", {}, `${c.industry} · score ${c.score} · ${movement}`)), close),
    el("p", {}, c.description), facts,
    el("section", { id: "reach" }, el("h2", {}, "Reach out"), el("p", { className: "wait" }, ranked ? "Checking which channels fit …" : "You can reach out as soon as the ranking is finished.")),
    el("section", { id: "fit", hidden: true }),
    el("section", { className: "about" }, el("h2", {}, "About this company"), c.about ? el("p", { className: "quote" }, `From their website: “${c.about}”`) : "", more,
      signals.length ? [el("h4", {}, "Buying signals"), ...signals] : "",
      el("details", {}, el("summary", {}, `Why it scores ${c.score}`), ...ai, el("h4", {}, c.ai_weight ? `Rule score: ${c.rule_score} (${Math.round((1 - c.ai_weight) * 100)}% of the total)` : "How the score adds up"), ...score, ...checks),
      el("div", { className: "links" }, link(c.website, "Website"), link(`https://www.google.com/maps/search/?api=1&query=${c.lat},${c.lon}`, "Open in Google Maps"),
        c.sources.map((s) => link(s, s.includes("wikidata") ? "Wikidata" : s.includes("arbeitsagentur") ? "Job ad" : "OpenStreetMap")))));
}

/* ---------- reaching out, next to the description ---------- */
let poll = null, reachTicket = 0;
async function loadReach() {
  clearTimeout(poll);
  const c = companies.find((x) => x.rank === current), mine = ++reachTicket;
  if (!c || !ranked) return;
  try {
    const row = await crmApi(`/map/${searchId}/${c.rank}`);
    if (mine !== reachTicket) return;
    desk.company = row; drawReach();
    if (row.stage !== "writing") loadFit(c, mine);
    if (row.stage === "writing") poll = setTimeout(loadReach, 1200);
  } catch (e) {
    if (mine !== reachTicket) return;
    $("reach").replaceChildren(el("h2", {}, "Reach out"), el("p", { className: "issue" }, e.message), el("button", { type: "button", className: "second", onclick: loadReach }, "Try again"));
  }
}
function drawReach() {
  const c = desk.company, at = $("company").scrollTop, contact = c.data.contacts || {};
  const reach = [contact.email, contact.phone].filter(Boolean).join(" · ");
  $("reach").replaceChildren(
    el("h2", {}, "Reach out", c.status !== "New" ? el("span", { className: "badge" + (/booked|Approved/.test(c.status) ? " good" : " wait") }, c.status) : ""),
    el("p", { className: "sub" }, (reach ? reach + ". " : "No email address or phone number found. ") + "Nothing is sent or dialled from here."),
    trackOf(c), c.stage === "channels" ? channelBox(c) : draftBox(c), callBox(c),
    c.id ? el("p", { className: "crmline" }, `Next: ${c.next_step || "nothing planned"}${c.next_step_date ? `, ${c.next_step_date}` : ""}. `, el("a", { href: `crm.html#${c.id}` }, "Open CRM record")) : "");
  $("company").scrollTop = at;
}
/* Which ads fit this company's situation (Build 3). Cities that are already supplied get no launch ads, so the section stays hidden there. */
async function loadFit(c, mine) {
  const r = await api(`api/ads/fit/${searchId}/${c.rank}`).catch(() => null);
  if (mine !== reachTicket || !r || !r.segments.length) return;
  const shots = r.ads.map((a) => { const cover = a.files.find((f) => f.endsWith("_cover.png")) || a.files[0];
    return el("a", { href: `ads.html#${a.run_id}`, title: a.copy.headline }, el("img", { src: `api/ads/file/${a.id}/${encodeURIComponent(cover)}?v=${a.version}`, alt: a.copy.headline, loading: "lazy" }), el("small", {}, a.chosen ? "✓ Chosen" : a.format_label)); });
  $("fit").replaceChildren(el("h2", {}, "Ads that fit"),
    el("ul", {}, ...r.segments.map((s) => el("li", {}, el("b", {}, s.label), ` for companies that ${s.because}`))),
    shots.length ? el("div", { className: "shots" }, ...shots) : el("p", { className: "sub" }, "No finished ad for this situation yet."),
    el("a", { className: "second asbutton", href: `ads.html?search=${searchId}&rank=${c.rank}` }, "Create ads for companies like this"));
  $("fit").hidden = false;
}
desk.refresh = loadReach;
/* A company enters the CRM only when you start something for it, not when you look at it. */
desk.ensure = async (c) => c.id || (await crmApi("/import", "POST", { search_id: c.search_id, ranks: [c.rank] })).ids[0];

/* ---------- results ---------- */
function render(s, keepView) {
  const before = companies.find((c) => c.rank === current)?.name;
  companies = s.companies; place = s.place; current = null; ranked = s.status === "done";
  pins.clearLayers(); markers.clear(); map.closePopup();
  if (area) { area.remove(); area = null; }
  const used = new Map();
  for (const c of companies) {
    // Companies at the same address would hide each other: fan them out by a few metres.
    const spot = `${c.lat.toFixed(5)},${c.lon.toFixed(5)}`, n = used.get(spot) || 0;
    used.set(spot, n + 1);
    const turn = n * 2.4, off = n ? 0.00022 : 0;
    const size = c.rank <= 10 ? 38 : c.rank <= 25 ? 31 : 26;
    const m = L.marker([c.lat + off * Math.sin(turn), c.lon + 1.5 * off * Math.cos(turn)], {
      icon: L.divIcon({ className: "pin", iconSize: [size, size], html: plate(c, size) }), zIndexOffset: (60 - c.rank) * 100,
      title: `${c.rank}. ${c.name}`, alt: `${c.rank}. ${c.name}` });
    m.bindPopup(el("div", {}, el("strong", {}, `${c.rank}. ${c.name}`), el("p", {}, `${c.industry} · score ${c.score}`)), { maxWidth: 290, offset: [0, -size / 3], autoPan: false });
    m.off("click"); m.on("click", () => select(c.rank, "map"));
    m.addTo(pins); markers.set(c.rank, m);
  }
  $("pick").replaceChildren(el("option", { value: "" }, `All ${companies.length} companies`), ...companies.map((c) => el("option", { value: c.rank }, `${c.rank}. ${c.name} (${c.score})`)));
  $("list").replaceChildren(...companies.map((c) => {
    const b = el("button", { type: "button" }, plate(c, 32), el("span", { className: "grow" }, el("b", {}, c.name), el("span", { className: "sub" }, c.industry + (c.signals.length ? ` · ${c.signals.length} signal${c.signals.length > 1 ? "s" : ""}` : "") + (c.confirmed_by ? ` · ${c.confirmed_by.length} source${c.confirmed_by.length === 1 ? "" : "s"}` : ""))), el("em", {}, String(c.score)));
    b.dataset.rank = c.rank; b.onclick = () => select(c.rank, "list");
    return el("li", {}, b);
  }));
  $("count").textContent = `Top ${companies.length} in ${s.city}`;
  $("csv").href = `api/searches/${searchId}/companies.csv`;
  const t = s.stats;
  $("stats").textContent = `Chosen from ${t.candidates} companies within ${t.radius_km} km` + (t.found_jobs !== undefined ? ` (OpenStreetMap ${t.found_osm}, Wikidata ${t.found_wikidata}, job ads ${t.found_jobs})` : "") + `; ${t.researched} researched` +
    (t.website_unread ? `, ${t.website_unread} websites could not be read` : "") + (t.registered ? `, ${t.registered} found in the LEI register` : "") + (t.facts_checked ? `. ${t.facts_checked} facts rechecked, ${t.facts_removed} removed` : "") + `. ${s.status !== "done" ? "First ranking by rules; the AI is still working." : t.ai_ranked ? `AI ranked ${t.ai_ranked} of ${companies.length}.` + (t.ai_rejected ? ` ${t.ai_rejected} AI texts were rejected in the recheck.` : "") : "Ranked by rules only."}` +
    (t.seconds ? ` Time: ${Object.entries(t.seconds).map(([k, v]) => `${k} ${Math.round(v)} s`).join(", ")}.` : "");
  $("results").hidden = false;
  bounds = L.latLngBounds([...markers.values()].map((m) => m.getLatLng()));
  lockToCompanies(!keepView);
  const same = keepView && companies.find((c) => c.name === before);
  if (same) {  // the ranking changed while a company was open: keep it open
    current = same.rank; $("pick").value = same.rank; showCard(same); loadReach(); remember();
    markers.get(same.rank).getElement()?.classList.add("on"); markers.get(same.rank).openPopup();
    $("list").querySelector(`[data-rank="${same.rank}"]`).setAttribute("aria-current", "true");
  }
  if (!same) { $("company").hidden = true; document.body.classList.remove("has-company"); }
  const problem = [t.warning, t.ai_problem].filter(Boolean).join(" ");
  if (problem) notice(problem, true); else $("notice").hidden = true;
}
function notice(text, bad, extra) {
  $("notice").className = "notice" + (bad ? " bad" : "");
  $("notice").replaceChildren(el("p", {}, text), ...(extra ? [extra] : []));
  $("notice").hidden = false;
}

/* ---------- workflow view ---------- */
const SHORT = { discover: "Search", prerank: "Merge", widen: "Widen", research: "Websites", score: "Register", recheck: "Recheck", preview: "Map", rerank: "AI ranking", ground: "AI check", save: "Save" };
const SHARE = { discover: 1.6, research: 3, rerank: 2.2 };  // longer steps get longer bars
const openLogs = new Set();
const secs = (n) => n >= 60 ? `${Math.floor(n / 60)} min ${Math.round(n % 60)} s` : `${Math.round(n)} s`;
function showWorkflow(s) {
  const steps = s.workflow || [], box = $("workflow");
  box.hidden = !steps.some((x) => x.status !== "waiting");  // searches from before this feature have no steps
  if (box.hidden) return;
  const stopped = s.status === "failed", finished = s.status === "done";
  const at = steps.findIndex((x) => x.status === "running"), now = steps[at];
  $("wftitle").textContent = finished ? "How this list was made" : stopped ? "Search stopped" : now ? `Step ${at + 1} of ${steps.length}: ${now.label}` : "Starting";
  const percent = Math.round(s.progress * 100);
  $("wftime").textContent = (finished ? "" : `${percent}% · `) + secs(steps.reduce((t, x) => t + x.seconds, 0));
  $("segments").setAttribute("aria-valuenow", percent);
  $("wfnow").textContent = now ? now.summary || "Working …" : stopped ? s.error : "";
  box.classList.toggle("finished", finished);
  const state = (x) => stopped && x.status === "running" ? "failed" : x.status;
  // Update in place, so the bars move smoothly instead of restarting on every poll.
  if ($("segments").children.length !== steps.length) $("segments").replaceChildren(...steps.map((x) => {
    const seg = el("span", { title: x.label }, el("i"), el("b", {}, SHORT[x.id] || x.label));
    seg.style.setProperty("--share", SHARE[x.id] || 1);
    return seg;
  }));
  steps.forEach((x, i) => { const c = `seg ${state(x)}`, seg = $("segments").children[i]; if (seg.className !== c) seg.className = c; });
  const tops = new Map([...$("steps").querySelectorAll(".log")].map((d) => [d.dataset.id, d.querySelector("ul").scrollTop]));
  $("steps").replaceChildren(...steps.map((x) => {
    const st = state(x), li = el("li", { className: `step ${st}` }, el("span", { className: "dot", ariaHidden: "true" }, st === "done" ? "✓" : st === "failed" ? "!" : ""),
      el("div", { className: "head" }, x.label, x.seconds || st === "done" ? el("time", {}, x.seconds < 1 ? "under 1 s" : secs(x.seconds)) : ""));
    if (x.summary) li.append(el("p", {}, x.summary));
    if (x.parts) li.append(el("div", { className: "parts" }, ...x.parts.map((p) => el("div", { className: `part ${state(p)}` }, el("b", {}, p.label), p.status === "waiting" ? "Waiting" : p.summary + (p.seconds ? ` · ${secs(p.seconds)}` : "")))));
    if (x.log.length) {
      const d = el("details", { className: "log", open: openLogs.has(x.id) }, el("summary", {}, `Details (${x.log.length})`),
        el("ul", {}, ...x.log.map((l) => el("li", { className: l.kind }, el("span", {}, l.at), l.text))));
      d.dataset.id = x.id;
      d.ontoggle = () => { d.open ? openLogs.add(x.id) : openLogs.delete(x.id); };
      li.append(d);
    }
    return li;
  }));
  for (const d of $("steps").querySelectorAll(".log")) d.querySelector("ul").scrollTop = tops.get(d.dataset.id) || 0;
}

/* ---------- searching ---------- */
function showCity(p) {
  unlock();
  pins.clearLayers(); markers.clear(); companies = []; current = null; map.closePopup();
  if (area) area.remove();
  area = L.circle([p.lat, p.lon], { radius: 15000, color: "#8e2157", weight: 2, fillOpacity: 0.06, interactive: false }).addTo(map);
  map.fitBounds(area.getBounds(), { animate: !calm, paddingTopLeft: [covered().left + 10, covered().top + 10], paddingBottomRight: [10, 10] });
  $("results").hidden = true; $("showall").hidden = true; $("company").hidden = true; document.body.classList.remove("has-company");
}
async function follow(id, rank) {
  if (desk.phone) { busy(false); return toast("End the call first.", true); }
  const mine = ++ticket;
  searchId = id; current = null; remember();
  let shown = false, preview = false;
  openLogs.clear(); $("workflow").open = false; $("segments").replaceChildren(); $("notice").hidden = true;
  while (mine === ticket) {
    let s;
    try { s = await api(`api/searches/${id}${preview ? "?companies=false" : ""}`); if (preview && s.status === "done") s = await api(`api/searches/${id}`); } catch (e) { if (mine === ticket) notice(e.message, true); break; }
    if (mine !== ticket) return;
    showWorkflow(s);
    if (s.status === "done") { render(s, preview); loadRecent(); if (rank && companies.some((c) => c.rank === rank)) select(rank); break; }
    if (!shown && !s.companies.length) showCity(s.place);
    shown = true;
    if (s.companies.length) { render(s); preview = true; }
    if (s.status === "failed") {
      const again = el("button", { type: "button" }, "Continue search");
      again.onclick = async () => { try { await post(`api/searches/${id}/resume`); follow(id); } catch (e) { notice(e.message, true); } };
      notice("The search stopped. " + s.error, true, again);
      break;
    }
    await new Promise((r) => setTimeout(r, 900));
  }
  if (mine === ticket) busy(false);
}
const busy = (on) => { $("search").querySelector("button").disabled = on; };
async function begin(p, refresh = false) {
  $("choices").hidden = true; busy(true);
  try { follow((await post("api/searches", { place: { name: p.name, osm: p.osm, lat: p.lat, lon: p.lon, label: p.label || "", state: p.state || "" }, refresh })).id); }
  catch (e) { notice(e.message, true); busy(false); }
}
$("search").onsubmit = async (e) => {
  e.preventDefault(); $("choices").hidden = true; busy(true);
  try {
    const { places } = await api("api/places?q=" + encodeURIComponent($("city").value));
    if (places.length === 1) return begin(places[0]);
    busy(false);
    $("choices").replaceChildren("Which one do you mean?", ...places.map((p) => { const b = el("button", { type: "button" }, p.label); b.onclick = () => begin(p); return b; }));
    $("choices").hidden = false;
  } catch (err) { notice(err.message, true); busy(false); }
};
$("refresh").onclick = () => place && begin(place, true);
async function loadRecent() {
  const rows = await api("api/recent").catch(() => []);
  $("recent").hidden = !rows.length;
  $("recent").replaceChildren("Saved:", ...rows.map((r) => { const b = el("button", { type: "button" }, r.city); b.onclick = () => follow(r.id); return b; }));
}
loadRecent();
const start = location.hash.match(/^#([0-9a-f-]{36})(?:\/(\d+))?$/);
if (start) follow(start[1], Number(start[2]));
