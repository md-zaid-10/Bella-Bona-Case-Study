"use strict";
async function ad(path, method = "GET", body) {
  let r;
  try { r = await fetch("api/ads" + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body) }); }
  catch { throw new Error("The app is not answering. Check that it is still running in the terminal."); }
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof out.detail === "string" ? out.detail : "Something went wrong. Check the terminal for details.");
  return out;
}
let base = null, round = null, tab = "options", picks = new Set(), poll = null, drawn = "";
const WORK = { planning: "Choosing angles and formats", writing: "Writing the texts", checking: "Checking the texts", drawing: "Drawing the ads", saving: "Saving your choice" };
const busy = () => round && !["choose", "failed"].includes(round.stage);
const src = (a, f, dl) => `api/ads/file/${a.id}/${encodeURIComponent(f)}?v=${a.version}${dl ? "&download=true" : ""}`;
const files = (a) => a.files.filter((f) => !f.endsWith("_cover.png"));

/* ---------- start ---------- */
async function load(id) {
  base = await ad("");
  const opts = (list, first) => [el("option", { value: "" }, first), ...list.map((x) => el("option", { value: x.id }, x.label))];
  if (!$("persona").options.length) {
    $("persona").replaceChildren(...opts(base.personas, "Anyone who fits the angle"));
    $("angle").replaceChildren(...opts(base.angles, "Surprise me, all different"));
    $("count").append(...Array.from({ length: base.count.max }, (_, i) => el("label", {}, el("input", { type: "radio", name: "count", value: i + 1, checked: i + 1 === base.count.default }), el("span", {}, String(i + 1)))));
    amount(); $("batch").textContent = `Make a batch of ${base.batch}`;
  }
  const many = (n, one) => n ? `${n} ${one}${n === 1 ? "" : "s"}` : "";
  const when = (t) => new Date(t).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  $("companies").replaceChildren(...base.runs.map((r) => {
    const b = el("button", { type: "button" }, el("b", {}, r.city), el("small", {}, when(r.created_at)), el("small", { className: "made" }, [many(r.images, "image"), many(r.videos, "video")].filter(Boolean).join(", ") || "Starting"), r.chosen ? el("span", { className: "badge good" }, `${r.chosen} chosen`) : "");
    b.setAttribute("aria-current", String(r.id === (id || round?.id))); b.onclick = () => { tab = "options"; open(r.id); };
    return el("li", {}, b);
  }));
}
async function open(id) {
  if (round?.id !== id) picks = null;
  history.replaceState(null, "", "#" + id);
  await refresh(id);
  await load(id);
}
async function refresh(id = round?.id) {
  clearTimeout(poll);
  const was = busy();
  round = await ad("/runs/" + id);
  picks ??= new Set(round.ads.filter((a) => a.chosen).map((a) => a.id));
  draw();
  if (busy()) poll = setTimeout(() => refresh().catch((e) => toast(e.message, true)), 900);
  else if (was) load();
}
const pick = (name) => document.querySelector(`input[name=${name}]:checked`)?.value, wanted = () => Number(pick("count") || 4);
let basis = null;  // the map or a company on it: where the ads get their target group from
const brief = (extra) => ({ n: wanted(), ...(basis ? { search_id: basis.search_id, rank: basis.rank } : { city: $("town").value }), media: pick("media"), idea: $("idea").value, persona: $("persona").value, angle: $("angle").value, hook: $("hook").value, ...extra });
const ofThese = (n) => `${n} ${n === 1 ? "ad" : "ads"}`;
/* One ad cannot be an image and a video, so "Both" needs at least two. */
function amount() {
  const n = wanted(), both = document.querySelector("input[name=media][value=both]");
  both.disabled = n === 1; if (n === 1 && both.checked) document.querySelector("input[name=media][value=image]").checked = true;
  $("make").textContent = n === 1 ? "Create 1 new ad" : `Create ${n} new ads`;
  if ($("forgroups")) $("forgroups").textContent = `Create ${ofThese(n)} for these groups`;
  bar(); if (tab === "results") draw();
}
$("brief").onchange = (e) => { if (e.target.type === "radio") amount(); };
async function start(body) { const { id } = await ad("", "POST", body); tab = "options"; await open(id); $("work").scrollTop = 0; }
$("brief").onsubmit = (e) => { e.preventDefault(); act(() => start(brief({ kind: "options" })))({ currentTarget: $("make") }); };
$("batch").onclick = act(() => start({ kind: "batch", city: $("town").value }));
for (const t of ["options", "chosen", "results"]) $("t-" + t).onclick = () => { tab = t; drawn = ""; draw(); };

/* ---------- what the map suggests ---------- */
let hints = null;
function showBasis() {
  $("basis").hidden = !basis;
  if (basis) $("basis").replaceChildren(el("span", {}, "For ", el("b", {}, basis.name), basis.why ? el("small", {}, basis.why) : ""), el("button", { type: "button", ariaLabel: "Remove", title: "Remove", onclick: () => { basis = null; $("angle").value = $("persona").value = ""; showBasis(); drawn = ""; draw(); } }, "×"));
}
async function fromAddress() {  // opened from a company on the map
  const q = new URLSearchParams(location.search), search = q.get("search"), rank = Number(q.get("rank"));
  if (!search || !rank) return;
  const r = await ad(`/fit/${search}/${rank}`);
  $("town").value = r.city;
  basis = { search_id: search, rank, name: `companies like ${r.company}`, why: "They " + r.segments.map((s) => s.because).join(", ") + ". The name never appears in the ad." };
  history.replaceState(null, "", "ads.html" + location.hash);
  showBasis(); toast("Choose how many ads and whether you want images or videos");
}
function ideaBox() {
  if (!hints?.ideas.length || basis) return "";
  const top = hints.ideas.slice(0, 5);
  return el("details", { className: "glass box ideas", open: !!hints.open, ontoggle: (e) => { hints.open = e.currentTarget.open; } }, el("summary", {}, `What your ${hints.city} map suggests `, el("small", {}, `${top[0].count} of ${top[0].total} companies ${top[0].because}`)),
    ...top.map((x) => el("div", { className: "idea" }, el("b", {}, `${x.count} of ${x.total}`), el("span", {}, `${x.because}. `, el("small", {}, `Fits: ${x.label}, for ${x.persona_label}`)),
      el("button", { type: "button", className: "second", onclick: () => { $("town").value = hints.city; $("angle").value = x.angle; $("persona").value = x.persona; $("idea").value = ""; toast("Angle and audience are filled in on the left"); } }, "Use"))),
    el("div", { className: "row" }, el("button", { id: "forgroups", type: "button", className: "main", disabled: busy(), onclick: act(() => start({ kind: "options", n: wanted(), media: pick("media"), search_id: hints.search_id })) }, `Create ${ofThese(wanted())} for these groups`)));
}

/* ---------- options ---------- */
function preview(a) {
  const shot = picture(a);
  if (!files(a).length) return shot;
  const look = () => zoom(a, Number(shot.dataset.at || 0));
  const img = shot.matches("img") ? shot : shot.querySelector("img");
  if (img) { img.classList.add("zoomable"); img.onclick = look; }
  return el("div", { className: "frame" }, shot, el("button", { type: "button", className: "enlarge", title: "Show this ad in large", ariaLabel: `Enlarge: ${a.copy.headline}`, onclick: look }, "⤢ Enlarge"));
}
function picture(a) {
  const f = files(a);
  if (!f.length) return el("div", { className: "blank shot" }, a.status === "blocked" ? "Not drawn: the text did not pass the check" : el("span", { className: "spin" }));
  if (f[0].endsWith(".mp4")) return el("video", { className: "shot tall", src: src(a, f[0]), poster: src(a, a.files[1]), controls: true, preload: "metadata", playsInline: true });
  if (a.format !== "carousel") return el("img", { className: "shot", src: src(a, f[0]), alt: a.copy.headline, loading: "lazy" });
  let i = 0;
  const img = el("img", { className: "shot square", src: src(a, f[0]), alt: a.copy.headline }), pos = el("span", {}, `1 / ${f.length}`);
  const box = el("div", { className: "slides" }), go = (d) => { i = (i + d + f.length) % f.length; box.dataset.at = i; img.src = src(a, f[i]); pos.textContent = `${i + 1} / ${f.length}`; };
  box.append(img, el("div", { className: "turn" }, el("button", { type: "button", ariaLabel: "Previous card", onclick: () => go(-1) }, "‹"), pos, el("button", { type: "button", ariaLabel: "Next card", onclick: () => go(1) }, "›")));
  return box;
}
/* The large view. The arrows go through the cards of a carousel and then on to the next ad. */
let gallery = [];
const nameOf = (a, i, all) => a.format === "static" ? ["Portrait", "Square"][i] : all.length > 1 ? `Card ${i + 1}` : "";
function zoom(a, i = 0) {
  const list = gallery.filter((x) => files(x).length), f = files(a), at = list.findIndex((x) => x.id === a.id), movie = f[i].endsWith(".mp4"), v = $("viewer");
  document.querySelectorAll("#view video").forEach((x) => x.pause());
  const step = (d) => {
    if (a.format === "carousel" && f[i + d]) return zoom(a, i + d);
    const b = list[(at + d + list.length) % list.length];
    zoom(b, d < 0 && b.format === "carousel" ? files(b).length - 1 : 0);
  };
  const many = list.length > 1 || f.length > 1, arrow = (d, sign, label) => many ? el("button", { type: "button", className: "side-arrow", ariaLabel: label, onclick: () => step(d) }, sign) : "";
  v.replaceChildren(
    el("header", {}, el("span", {}, el("b", {}, a.angle_label), ` ${a.format_label}, ad ${at + 1} of ${list.length}`), el("button", { type: "button", className: "shut", ariaLabel: "Close", title: "Close (Esc)", onclick: () => v.close() }, "×")),
    el("div", { className: "stage" }, arrow(-1, "‹", "Previous"), movie ? el("video", { src: src(a, f[i]), poster: src(a, a.files[1]), controls: true, autoplay: true, playsInline: true }) : el("img", { src: src(a, f[i]), alt: a.copy.headline }), arrow(1, "›", "Next")),
    el("footer", {}, ...(f.length > 1 ? f.map((_, k) => { const b = el("button", { type: "button", onclick: () => zoom(a, k) }, nameOf(a, k, f)); b.setAttribute("aria-pressed", String(k === i)); return b; }) : []), el("a", { href: src(a, f[i], true), download: f[i] }, "Download")));
  v.onkeydown = (e) => { const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (d && many && e.target.tagName !== "VIDEO") { e.preventDefault(); step(d); } };
  v.onclick = (e) => { if (e.target === v || e.target.className === "stage") v.close(); };
  v.onclose = () => { if (!v.open) v.replaceChildren(); };  // also stops the sound
  if (!v.open) v.showModal();
  v.querySelector(".shut").focus();
}
function checkLine(a) {
  const c = a.checks || {}, out = [];
  if (a.status === "blocked") return (c.problems || []).map((p) => el("p", { className: "issue" }, "Not allowed: " + p));
  if (a.status !== "ready") return [];
  out.push(el("p", { className: "ok" }, `✓ Checked by ${c.by || "rules"}` + (c.stop ? `, stopping power ${c.stop} of 5` : "")));
  if (c.caught?.length) out.push(el("details", {}, el("summary", {}, c.replaced ? "The AI text failed the check, so an example text was used" : `${c.caught.length} problem${c.caught.length > 1 ? "s" : ""} found and fixed`), el("ul", {}, ...c.caught.map((x) => el("li", {}, x)))));
  for (const w of [...(c.look || []), c.warning, /^No voice/.test(c.voice || "") ? c.voice : ""].filter(Boolean)) out.push(el("p", { className: "issue" }, w));
  return out;
}
function card(a) {
  const ready = a.status === "ready", on = picks?.has(a.id), free = !busy();
  const use = el("button", { type: "button", className: "use", disabled: !ready || !free }, on ? "✓ Chosen" : "Use this ad");
  use.setAttribute("aria-pressed", String(!!on));
  const box = el("article", { className: `adcard${on ? " on" : ""}` }, preview(a),
    el("div", { className: "about" }, el("div", { className: "tags" }, el("span", { className: "badge" }, a.format_label), " ", a.angle_label, el("small", {}, ` for ${a.persona} in ${a.city}`)),
      a.copy.gist ? el("p", { className: "gist" }, a.copy.gist) : "", /compan/.test(a.why) ? el("p", { className: "gist" }, `Why: ${a.why}`) : "", ...checkLine(a)),
    el("div", { className: "acts" }, use, el("button", { type: "button", className: "second", disabled: !free || !["ready", "blocked"].includes(a.status), onclick: () => edit(a) }, "Edit"),
      base.ai ? el("button", { type: "button", className: "second", disabled: !free || !["ready", "blocked"].includes(a.status), onclick: () => again(a) }, "Try again") : ""));
  use.onclick = () => { picks.has(a.id) ? picks.delete(a.id) : picks.add(a.id); const yes = picks.has(a.id); box.classList.toggle("on", yes); use.textContent = yes ? "✓ Chosen" : "Use this ad"; use.setAttribute("aria-pressed", String(yes)); bar(); };
  return box;
}
function draw() {
  for (const t of ["options", "chosen", "results"]) $("t-" + t).setAttribute("aria-selected", String(tab === t));
  if (tab === "chosen") { bar(); return showChosen(); }
  if (tab === "results") { bar(); return showResults(); }
  if (!round) return;
  const key = JSON.stringify([round.id, round.stage, round.ads.map((a) => [a.id, a.version, a.status, a.chosen, a.copy])]);
  if (key === drawn) return;  // nothing changed: do not restart a playing video
  drawn = key;
  const n = round.ads.length, ready = round.ads.filter((a) => ["ready", "blocked"].includes(a.status)).length;
  const last = Math.max(0, ...round.ads.map((a) => a.round)), rounds = [...new Set(round.ads.map((a) => a.round))].sort((a, b) => b - a);
  const head = el("header", { className: "roundhead" }, el("h2", {}, busy() ? WORK[round.stage] || "Working" : "Pick the ads you want"),
    el("p", {}, busy() ? (round.stage === "drawing" ? `${ready} of ${n} finished. Videos take a few seconds each.` : "The texts are written, then checked against the brand facts.")
      : round.kind === "starter" ? "Four examples to start with. Choose any of them, or create new ones on the left." : `${ofThese(n)}${round.brief.idea ? ` for “${round.brief.idea}”` : round.brief.basis ? ` for ${round.brief.basis}` : ""}. Choose as many as you like, or create more.`),
    busy() ? el("div", { className: "progress" }, el("i", { style: `width:${round.stage === "drawing" ? 30 + 70 * ready / n : { planning: 4, writing: 12, checking: 24, saving: 90 }[round.stage] || 5}%` })) : "");
  const parts = [busy() ? "" : ideaBox(), head];
  if (round.stage === "failed") parts.push(el("section", { className: "glass box" }, el("p", { className: "issue" }, "This round stopped. " + round.error), el("button", { type: "button", className: "main", onclick: act(async () => { await ad(`/runs/${round.id}/resume`, "POST"); await refresh(); }) }, "Continue")));
  for (const r of rounds) parts.push(rounds.length > 1 ? el("h3", { className: "small" }, r === last ? "Newest" : `Round ${r}`) : "", el("div", { className: "grid" }, ...round.ads.filter((a) => a.round === r).map(card)));
  gallery = rounds.flatMap((r) => round.ads.filter((a) => a.round === r));
  $("view").replaceChildren(...parts.filter(Boolean));
  bar();
}
function bar() {
  const show = tab === "options" && round && !busy() && round.stage === "choose";
  $("bar").hidden = !show; if (!show) return;
  const saved = new Set(round.ads.filter((a) => a.chosen).map((a) => a.id)), same = saved.size === picks.size && [...picks].every((x) => saved.has(x));
  $("bar").replaceChildren(el("b", {}, picks.size ? `${picks.size} chosen` : "Nothing chosen yet"),
    el("button", { type: "button", className: "main", disabled: same, onclick: act(async () => { const k = picks.size; await ad(`/runs/${round.id}/keep`, "POST", { ids: [...picks] }); await refresh(); toast(k ? `${k} ad${k > 1 ? "s" : ""} saved in creatives/chosen` : "Choice cleared"); }) }, same && saved.size ? "Saved" : "Save my choice"),
    el("button", { type: "button", className: "second", onclick: act(async () => { await ad(`/runs/${round.id}/more`, "POST", brief()); await refresh(); $("work").scrollTop = 0; }) }, `Create ${wanted()} more`));
}

/* ---------- changing one ad ---------- */
function dialog(title, ...kids) { $("editor").replaceChildren(el("h2", {}, title), ...kids); $("editor").showModal(); }
const closeIt = () => el("button", { type: "button", className: "second", onclick: () => $("editor").close() }, "Cancel");
function again(a) {
  const note = el("textarea", { rows: 3, maxLength: 300, placeholder: "For example: drier humour, shorter headline" });
  dialog("What should be different?", el("label", {}, "Your wish", note), el("div", { className: "row" }, el("button", { type: "button", className: "main", onclick: act(async () => { await ad(`/runs/${round.id}/ads/${a.id}/redo`, "POST", { note: note.value }); picks.delete(a.id); $("editor").close(); await refresh(); }) }, "Write a new version"), closeIt()));
}
function edit(a) {
  const c = a.copy, f = {}, field = (k, label, rows) => { f[k] = el(rows ? "textarea" : "input", { value: c[k] || "", ...(rows ? { rows } : {}) }); return el("label", {}, label, f[k]); };
  const slides = (c.slides || []).map((s) => el("input", { value: s, ariaLabel: "Card text" })), rows = (c.rows || []).map((r) => r.map((x) => el("input", { value: x, ariaLabel: "Text in the picture" })));
  const moving = ["video", "audio"].includes(a.format);
  dialog("Edit this ad", field("headline", "Headline"), field("sub", "Supporting line"), field("cta", "Button"),
    rows.length && a.format !== "audio" ? el("fieldset", {}, el("legend", {}, "Text in the picture"), ...rows.map((r) => el("div", { className: "pair" }, ...r.filter((x, i) => i || r[0].value)))) : "",
    slides.length && a.format === "carousel" ? el("fieldset", {}, el("legend", {}, "Middle cards"), ...slides) : "", moving ? field("voice", "Spoken text", 4) : "", field("caption", "Text above the ad", 4),
    el("p", { className: "tips" }, "Your text goes through the same rules. Invented reviews, customers or numbers are blocked."),
    el("div", { className: "row" }, el("button", { type: "button", className: "main", onclick: act(async () => {
      const body = Object.fromEntries(Object.entries(f).map(([k, n]) => [k, n.value]));
      await ad(`/runs/${round.id}/ads/${a.id}/edit`, "POST", { voice: c.voice || "", ...body, slides: slides.map((s) => s.value), rows: rows.map((r) => r.map((x) => x.value)) }); $("editor").close(); await refresh();
    }) }, "Check and redraw"), closeIt()));
}

/* ---------- chosen ads ---------- */
async function showChosen() {
  const { ads: list } = await ad("/chosen");
  if (tab !== "chosen") return;
  gallery = list;
  $("view").replaceChildren(el("header", { className: "roundhead" }, el("h2", {}, "Chosen ads"), el("p", {}, list.length ? "The files are in the folder creatives/chosen in your project." : "Nothing here yet. Choose ads under Options and save your choice.")),
    el("div", { className: "grid" }, ...list.map((a) => el("article", { className: "adcard" }, preview(a),
      el("div", { className: "about" }, el("div", { className: "tags" }, el("span", { className: "badge" }, a.format_label), " ", a.angle_label, el("small", {}, ` for ${a.persona}`)), a.copy.hypothesis ? el("p", {}, a.copy.hypothesis) : "",
        el("details", {}, el("summary", {}, "Text above the ad"), el("p", {}, a.copy.caption))),
      el("div", { className: "acts" }, el("button", { type: "button", className: "second", onclick: act(async () => { await navigator.clipboard.writeText(a.copy.caption); toast("Text copied"); }) }, "Copy text"),
        el("button", { type: "button", className: "second", onclick: act(async () => { const { url } = await fetch("api/leads").then((x) => x.json()); await navigator.clipboard.writeText(`${url || location.origin + "/lunch-check.html"}?ad=${a.n}&city=${encodeURIComponent(a.city)}`); toast(url ? "Link to the Lunch-Check copied" : "Link to the local test page copied"); }) }, "Copy link"),
        ...files(a).map((f, i, all) => el("a", { className: "quiet", href: src(a, f, true), download: f }, nameOf(a, i, all) || "Download"))))))); 
}

/* ---------- results ---------- */
const pct = (a, b, d = 2) => b ? (100 * a / b).toFixed(d) + "%" : "0%";
async function showResults(data) {
  const r = data || await ad("/results"), { ads: list } = await ad("/chosen"), inbound = (await fetch("api/leads").then((x) => x.json()).catch(() => ({}))).ads || [];
  if (tab !== "results") return;
  const known = new Map(r.ads.map((x) => [x.id, x])), pool = round?.ads.filter((a) => a.status === "ready") || [];
  const top = Math.max(.00001, ...r.angles.map((x) => x.leads / x.views));
  const row = (a) => {
    const k = known.get(a.id), v = ["views", "clicks", "leads"].map((n) => el("input", { type: "number", min: 0, value: k && !k.simulated ? k[n] : "", placeholder: "0", ariaLabel: n }));
    return el("tr", {}, el("td", {}, `${a.copy.headline} `, el("small", {}, a.format_label)), ...v.map((i) => el("td", {}, i)), el("td", {}, el("button", { type: "button", className: "second", onclick: act(async () => { await ad(`/${a.id}/result`, "PUT", { views: +v[0].value, clicks: +v[1].value, leads: +v[2].value }); toast("Result saved"); showResults(); }) }, "Save")));
  };
  $("view").replaceChildren(el("header", { className: "roundhead" }, el("h2", {}, "What worked"), el("p", {}, `Winners are judged by leads per view. An ad needs about ${r.needed.toLocaleString("en-GB")} views before its click rate means anything.`)),
    r.simulated ? el("p", { className: "sim" }, "These numbers are simulated to show the loop. ", el("button", { type: "button", className: "quiet", onclick: act(async () => showResults(await ad("/results/simulated", "DELETE"))) }, "Delete simulated numbers")) : "",
    r.angles.length ? el("section", { className: "glass box" }, el("h2", {}, "Angles, best first"), ...r.angles.map((x) => el("div", { className: "rank" }, el("b", {}, x.label), el("div", { className: "track2" }, el("i", { style: `width:${100 * x.leads / x.views / top}%` })),
      el("span", {}, `${x.leads} leads from ${x.views.toLocaleString("en-GB")} views, ${pct(x.clicks, x.views)} clicked`))),
      el("div", { className: "row" }, el("button", { type: "button", className: "main", disabled: busy(), onclick: act(() => start({ kind: "options", winners: true, n: wanted(), media: pick("media"), city: $("town").value })) }, `Create ${ofThese(wanted())} from the winners`), el("span", { className: "tips" }, "About 70% repeat what worked, 30% try something else."))) : "",
    inbound.length ? el("section", { className: "glass box" }, el("h2", {}, "Leads from the Lunch-Check"), ...inbound.map((x) => el("div", { className: "idea" }, el("b", {}, x.ad || "No ad"), el("span", {}, x.headline), el("span", {}, `${x.leads} lead${x.leads === 1 ? "" : "s"}${x.test ? " (test)" : ""}`)))) : "",
    el("section", { className: "glass box" }, el("h2", {}, r.angles.length ? "Add more results" : "No results yet"), el("p", {}, "Enter the numbers from Meta or LinkedIn for your chosen ads, or simulate results to see how the loop works."),
      list.length ? el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...["Ad", "Views", "Clicks", "Leads", ""].map((h) => el("th", {}, h)))), el("tbody", {}, ...list.map(row)))) : "",
      el("div", { className: "row" }, el("button", { type: "button", className: "second", disabled: !pool.length, onclick: act(async () => { showResults(await ad("/results/simulate", "POST", { ids: pool.map((a) => a.id) })); }) }, `Simulate results for this round (${pool.length} ads)`))));
}

try { $("back").href = "./" + (sessionStorage.getItem("map") || ""); } catch { /* the plain link works too */ }
(async () => {
  await load();
  const open_map = (() => { try { return (sessionStorage.getItem("map") || "").match(/[0-9a-f-]{36}/)?.[0]; } catch { return null; } })();
  hints = await ad("/ideas" + (open_map ? "?search_id=" + open_map : "")).catch(() => null);
  $("town").replaceChildren(...(hints?.cities || ["Nürnberg"]).map((c) => el("option", { value: c }, c)));
  await fromAddress().catch((e) => toast(e.message, true));
  const want = location.hash.slice(1);
  if (base.runs.some((r) => r.id === want)) return open(want);
  if (base.runs.length) return open(base.runs[0].id);
  await start({ kind: "starter" });
})().catch((e) => toast(e.message, true));
