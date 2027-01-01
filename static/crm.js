"use strict";
let current = null, poll = null;

/* ---------- list ---------- */
async function loadList() {
  const { companies } = await crmApi("");
  $("empty").hidden = companies.length > 0;
  const mark = (c) => c.stage === "approval" ? ["Needs your approval", "wait"] : c.stage === "writing" ? ["Writing", ""] : c.stage === "failed" ? ["Problem", "wait"]
    : c.status === "New" ? ["Choose channels", "wait"] : [c.status, /booked|Approved/.test(c.status) ? "good" : ""];
  $("companies").replaceChildren(...companies.map((c) => {
    const [text, tone] = mark(c);
    const b = el("button", { type: "button" }, el("b", {}, c.name), el("small", {}, `${c.industry} `), el("span", { className: `badge ${tone}` }, text), c.is_test ? [" ", el("span", { className: "badge test" }, "Test")] : "");
    b.setAttribute("aria-current", String(c.id === current)); b.onclick = () => open(c.id);
    return el("li", {}, b);
  }));
  return companies;
}
$("addtest").onclick = act(async () => { const { ids } = await crmApi("/test-data", "POST"); await loadList(); open(ids[0]); toast("Three invented companies added"); });
$("addmap").onclick = act(async () => {
  $("picker").hidden = !$("picker").hidden;
  if ($("picker").hidden) return;
  const rows = await fetch("api/recent").then((r) => r.json());
  if (!rows.length) { $("picker").hidden = true; throw new Error("There is no finished search yet. Search for a city on the map first."); }
  $("searches").replaceChildren(...rows.map((r) => el("option", { value: r.id }, `${r.city}, ${new Date(r.finished_at).toLocaleString("en-GB", { dateStyle: "short", timeStyle: "short" })}`)));
  await candidates();
});
async function candidates() {
  const s = await fetch(`api/searches/${$("searches").value}`).then((r) => r.json());
  $("candidates").replaceChildren(...s.companies.slice(0, 25).map((c) => el("label", {}, el("input", { type: "checkbox", value: c.rank, checked: c.rank <= 10 }), el("span", {}, `${c.rank}. ${c.name} (${c.score})`))));
}
$("searches").onchange = act(candidates);
$("picker").onsubmit = async (e) => {
  e.preventDefault();
  const ranks = [...$("candidates").querySelectorAll(":checked")].map((x) => Number(x.value)), b = $("picker").querySelector("button");
  if (!ranks.length || ranks.length > 10) return toast("Select between 1 and 10 companies.", true);
  b.disabled = true; b.textContent = "Reading contact data …";
  try { const { ids } = await crmApi("/import", "POST", { search_id: $("searches").value, ranks }); $("picker").hidden = true; await loadList(); open(ids[0]); } catch (err) { toast(err.message, true); }
  b.disabled = false; b.textContent = "Add selected";
};

/* ---------- one company ---------- */
async function open(id) {
  if (desk.phone && id !== current) return toast("End the call first.", true);
  current = id; history.replaceState(null, "", "#" + id);
  await refresh();
}
async function refresh(flash) {
  clearTimeout(poll);
  const id = current;
  try { const c = await crmApi("/" + id); if (id !== current) return; const old = desk.company; desk.company = c; draw(flash ? old : null); await loadList(); }
  catch (e) { toast(e.message, true); return; }
  if (desk.company.stage === "writing") poll = setTimeout(refresh, 1200);
}
function draw(old) {
  const c = desk.company, d = c.data;
  const scroll = $("work").scrollTop;
  $("work").replaceChildren(el("div", { className: "columns" },
    el("div", { className: "stack" }, header(c, d), c.stage === "channels" ? channelBox(c) : "", ["writing", "approval", "ready", "failed"].includes(c.stage) ? draftBox(c) : "", callBox(c)),
    el("div", { className: "stack record" }, recordBox(c, old), historyBox(c))));
  $("work").scrollTop = scroll;
}
function header(c, d) {
  const contact = d.contacts || {}, person = d.decision_maker;
  const booked = /booked/.test(c.status);
  const fact = (k, v) => el("div", {}, el("span", {}, k + " "), v);
  return el("section", { className: "glass box" },
    el("div", { className: "title" }, el("h2", {}, c.name), c.is_test ? el("span", { className: "badge test" }, "Invented test company") : "", booked ? el("span", { className: "badge good" }, c.status) : ""),
    el("div", { className: "facts" }, fact("Industry", d.industry), fact("Employees", d.employees ? d.employees.toLocaleString("en-GB") : "unknown"), fact("Canteen", d.canteen.value),
      fact("Contact", person ? `${person.name}, ${person.role}` : "not found"), fact("Writes to", c.persona), fact("Email", contact.email || "not found"), fact("Phone", contact.phone || "not found"), fact("From", c.source)),
    d.signals?.length ? el("div", { className: "facts" }, fact("Signals", d.signals.map((s) => s.label).join(", "))) : "",
    d.lead ? el("p", { className: "safe" }, `Asked for a Lunch-Check: ${d.lead.people} people, ${d.lead.days} days a week, about ${d.lead.cost.toLocaleString("en-GB")} € a month. ` + (d.lead.tasting ? "Wants a tasting. " : "") + (c.consent.includes("ai_call") ? "Agreed to an AI call." : "")) : "",
    trackOf(c));
}

/* ---------- CRM record ---------- */
function recordBox(c, old) {
  const field = (key, label, node) => {
    node.value = c[key]; if (old && old.id === c.id && old[key] !== c[key]) node.classList.add("flash");
    node.onchange = act(async () => { await crmApi("/" + c.id, "PATCH", { [key]: node.value }); await refresh(); });
    return el("label", {}, label, node);
  };
  const statuses = ["New", "Draft ready", "Approved", "Tasting booked", "Demo booked", "Follow up", "Not interested"];
  return el("section", { className: "glass box" }, el("h2", {}, "CRM record"), field("status", "Status", el("select", {}, ...statuses.map((s) => el("option", { value: s }, s)))),
    field("next_step", "Next step", el("input")), field("next_step_date", "Date", el("input", { placeholder: "none" })), field("call_summary", "Call summary", el("textarea", { rows: 5, placeholder: "Filled in after the call" })),
    c.objections ? el("label", {}, "Objections", el("div", {}, c.objections)) : "", el("label", {}, "Opt-ins", el("div", {}, c.consent.length ? c.consent.map((x) => CHANNEL[x]).join(", ") : "none")));
}
function historyBox(c) {
  let sure = false;
  const remove = el("button", { type: "button", className: "quiet", style: "margin:0" }, "Remove from the CRM");
  remove.onclick = act(async () => {
    if (desk.phone) throw new Error("End the call first.");
    if (!sure) { sure = true; remove.textContent = "Click again to remove it with its calls"; return; }
    await crmApi("/" + c.id, "DELETE");
    current = desk.company = null; history.replaceState(null, "", "crm.html");
    $("work").replaceChildren(el("p", { className: "glass blank" }, "Choose a company on the left.")); await loadList();
  });
  return el("section", { className: "glass box" }, el("h2", {}, "History"), el("ul", { className: "history" }, ...c.log.map((l) => el("li", {}, el("b", {}, l.who + " "), l.text, " ",
    el("span", {}, new Date(l.at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" }))))), el("div", { className: "row" }, remove));
}

desk.refresh = refresh;
try { $("back").href = "./" + (sessionStorage.getItem("map") || ""); } catch { /* the plain link works too */ }
loadList().then((all) => { const id = location.hash.slice(1); if (all.some((c) => c.id === id)) open(id); else if (all.length) open(all[0].id); }).catch((e) => toast(e.message, true));
