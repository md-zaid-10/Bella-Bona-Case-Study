"use strict";
const $ = (id) => document.getElementById(id);
/* Outreach for one company: channels, drafts, approval and practice call. Used by the map and by the CRM page. */
/* Builds elements with textContent only, so text from websites or AI can never run as code. */
function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k in n ? (n[k] = v) : n.setAttribute(k, v);
  n.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== "" && k !== false));
  return n;
}
async function crmApi(path, method = "GET", body) {
  let r;
  try { r = await fetch("api/crm" + path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body && JSON.stringify(body) }); }
  catch { throw new Error("The app is not answering. Check that it is still running in the terminal."); }
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof out.detail === "string" ? out.detail : "Something went wrong. Check the terminal for details.");
  return out;
}
let toastTimer;
function toast(text, bad) { $("toast").textContent = text; $("toast").className = bad ? "bad" : ""; $("toast").hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { $("toast").hidden = true; }, 5000); }
const act = (fn) => async (e) => { e?.preventDefault?.(); const b = e?.currentTarget; if (b && "disabled" in b) b.disabled = true; try { await fn(e); } catch (err) { toast(err.message, true); } finally { if (b && "disabled" in b) b.disabled = false; } };

const CHANNEL = { letter: "Letter", linkedin: "LinkedIn", email: "Email", phone: "Call by a person", ai_call: "AI voice call" };
const OBJECTION = { canteen: "Canteen objection", too_expensive: "Price objection", home_office: "Home office", have_supplier: "Has a supplier", no_time: "No time", is_this_a_robot: "Asked if it is a robot" };
/* What the page tells this file: which company is open, how to load it again, and how to put it into the CRM first. */
const desk = { company: null, phone: null, all: {}, refresh: async () => {}, ensure: async (c) => c.id };   // all: open decisions per company, kept while you look at others

const box = (title, text, ...kids) => el("section", { className: "glass box" }, el("h2", {}, title), text ? el("p", {}, text) : "", ...kids);

function trackOf(c) {
  const at = { channels: 0, writing: 1, failed: 1, approval: 2, ready: c.calls.length ? 5 : 3 }[c.stage];
  return el("div", { className: "track" }, ...["Channels", "Drafts", "Approval", "Call", "CRM"].map((n, i) => el("div", { className: i < at ? "done" : i === at ? "now" + (c.stage === "writing" ? " busy" : "") : "" }, el("i"), n)));
}

function channelBox(c) {
  const boxes = c.options.map((o) => {
    const input = el("input", { type: "checkbox", value: o.id, checked: o.suggested, disabled: !o.possible });
    return el("label", { className: "option" + (o.possible ? "" : " off") }, input, el("div", {}, el("b", {}, o.label), o.suggested ? el("span", { className: "badge good" }, "Suggested") : o.possible ? "" : el("span", { className: "badge" }, "Not possible")),
      el("p", {}, o.why, o.possible && o.needs ? ` You can draft it, but ${o.needs} is still missing.` : ""), o.lock ? el("p", { className: "lock" }, o.lock) : "");
  });
  const lang = el("select", { ariaLabel: "Language of the drafts" }, el("option", { value: "de", selected: c.language === "de" }, "German drafts"), el("option", { value: "en", selected: c.language === "en" }, "English drafts"));
  return box("1. Choose the channels", "Suggested from this company's own data. You decide which ones are used.", el("div", { className: "options" }, ...boxes),
    el("div", { className: "row" }, el("button", { type: "button", className: "main", onclick: act(async () => {
      const channels = boxes.map((b) => b.querySelector("input")).filter((i) => i.checked).map((i) => i.value);
      if (!channels.length) throw new Error("Choose at least one channel.");
      const id = await desk.ensure(c); delete desk.all[id]; await crmApi(`/${id}/channels`, "POST", { channels, language: lang.value }); await desk.refresh();
    }) }, "Write the drafts"), lang));
}

function draftBox(c) {
  if (c.stage === "writing") return box("2. Drafts", "The drafts are being written and checked. This can take up to a minute.");
  const again = el("button", { type: "button", className: "second", onclick: act(async () => { delete desk.all[c.id]; await crmApi(`/${c.id}/restart`, "POST"); await desk.refresh(); }) }, "Choose channels again");
  if (c.stage === "failed") return box("2. Drafts", "Writing the drafts failed: " + c.error, again);
  const review = c.stage === "approval", decisions = desk.all[c.id] ??= {};
  const cards = c.steps.map((s) => {
    const open = review && s.status === "draft", choice = (decisions[s.step] ??= { action: "", subject: s.subject, body: s.body, note: "" });
    if (!open) return el("article", { className: `draft ${s.status}` }, stepHead(s), s.gist ? el("p", { className: "gist" }, "In short: " + s.gist) : "", s.subject ? el("b", {}, s.subject) : "", el("pre", {}, s.body));
    const card = el("article", { className: `draft ${choice.action}` }, stepHead(s), s.gist ? el("p", { className: "gist" }, "In short: " + s.gist) : "");
    if (["email", "letter"].includes(s.channel)) card.append(el("input", { value: choice.subject, ariaLabel: "Subject", oninput: (e) => { choice.subject = e.target.value; } }));
    card.append(el("textarea", { value: choice.body, ariaLabel: "Text", rows: 4, oninput: (e) => { choice.body = e.target.value; } }));
    for (const i of s.issues) card.append(el("p", { className: "issue" }, "Check this: " + i));
    const why = el("input", { className: "why", placeholder: "What should change?", value: choice.note, hidden: choice.action !== "rewrite", oninput: (e) => { choice.note = e.target.value; } });
    const buttons = [["approve", "Approve", "ok"], ["rewrite", "Ask for a rewrite", "re"], ["reject", "Reject", "no"]].map(([a, text, tone]) => {
      const b = el("button", { type: "button", className: tone }, text);
      b.setAttribute("aria-pressed", String(choice.action === a));
      b.onclick = () => { choice.action = a; card.className = `draft ${a}`; why.hidden = a !== "rewrite"; buttons.forEach((x) => x.setAttribute("aria-pressed", String(x === b))); count(); };
      return b;
    });
    card.append(el("div", { className: "choice" }, ...buttons), why);
    return card;
  });
  const open = c.steps.filter((s) => s.status === "draft");
  const send = el("button", { type: "button", className: "main" });
  const count = () => { const n = open.filter((s) => decisions[s.step].action).length; send.textContent = n < open.length ? `Decide on all drafts (${n} of ${open.length})` : "Confirm my decisions"; send.disabled = n < open.length; };
  send.onclick = async () => {
    send.disabled = true;
    try { await crmApi(`/${c.id}/review`, "POST", { decisions: Object.fromEntries(open.map((s) => [s.step, decisions[s.step]])) }); delete desk.all[c.id]; await desk.refresh(); } catch (e) { toast(e.message, true); count(); }
  };
  if (review) count();
  return box(review ? "2. Review and approve" : "2. Approved drafts", review ? "Edit the text directly. Nothing counts as approved until you confirm." : "Saved as drafts. There is no send button on purpose.", ...cards, el("div", { className: "row" }, review ? send : "", again));
}
function stepHead(s) {
  const lock = desk.company.options.find((o) => o.id === s.channel)?.lock;
  return el("header", {}, el("b", {}, CHANNEL[s.channel]), el("time", {}, `Day ${s.day}`), s.status !== "draft" ? el("span", { className: "badge" + (s.status === "approved" ? " good" : "") }, s.status === "approved" ? "Approved" : s.status === "rejected" ? "Rejected" : "Rewrite") : "",
    lock ? el("span", { className: "badge wait", title: lock }, s.channel === "phone" ? "Person only" : s.step === "li_connect" ? "Person only" : "Locked until opt-in") : "", s.writer === "template" ? el("span", { className: "badge" }, "Standard text, AI not available") : "");
}

/* ---------- the call ---------- */
function callBox(c) {
  const live = el("div", { id: "live" });
  if (desk.phone) setTimeout(() => desk.phone?.draw(), 0);
  else {
    const lang = el("select", { ariaLabel: "Language of the call" }, el("option", { value: "en" }, "Call in English"), el("option", { value: "de" }, "Call in German"));
    live.append(el("div", { className: "row" }, el("button", { type: "button", className: "main", onclick: act(async () => startCall(await desk.ensure(c), lang.value, true)) }, "Start simulated call"), lang,
      el("button", { type: "button", className: "second", onclick: act(async () => startCall(await desk.ensure(c), lang.value, false)) }, "Practise by typing")),
      el("p", { className: "tips" }, "Try: “We already have a canteen” and “That sounds too expensive”, then agree to a tasting. Use headphones for a clean recording."),
      c.consent.includes("ai_call") ? "" : el("p", { className: "issue" }, "In real life this company would first have to opt in to an AI call."));
  }
  return box("3. Qualification call", "A simulation: you play the prospect at this computer. Nobody is dialled.", live, ...c.calls.map(pastCall));
}
function pastCall(x) {
  const when = new Date(x.started_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
  return el("div", { className: "past" }, el("b", {}, `Call on ${when}`), ` · ${Math.floor(x.seconds / 60)}:${String(x.seconds % 60).padStart(2, "0")} min`,
    el("div", { className: "goals" }, ...x.objections.map((o) => el("span", { className: "badge hit" }, OBJECTION[o] || o)), x.booking ? el("span", { className: "badge hit" }, `${x.booking.kind} on ${x.booking.slot}`) : ""),
    x.recording ? el("audio", { controls: true, preload: "none", src: `api/crm/calls/${x.id}/recording` }) : "",
    x.recording ? el("a", { href: `api/crm/calls/${x.id}/recording`, download: `simulated-call-${x.id.slice(0, 8)}.webm`, className: "quiet" }, "Download recording") : "",
    el("details", {}, el("summary", {}, "Transcript"), el("div", { className: "lines" }, ...x.transcript.map(line))));
}
const line = (l) => el("div", { className: `line ${l.who}` }, el("small", {}, l.who === "agent" ? "Bella (AI)" : "You, as the prospect"), l.text);

async function startCall(id, language, voice) {
  let mic = null;
  if (voice) {
    try { mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); }
    catch { throw new Error("The microphone is blocked. Allow it in the browser's address bar, or practise by typing."); }
  }
  const p = desk.phone = { state: { lines: [], objections: [], booking: null }, text: "Connecting …", started: Date.now(), voice, chunks: [] };
  const speaker = new AudioContext(), mix = speaker.createMediaStreamDestination(), meter = speaker.createAnalyser();
  meter.connect(speaker.destination); meter.connect(mix); meter.fftSize = 256;
  let playAt = 0, playing = new Set(), ear = null, recorder = null, closed = false;
  if (mic) {
    speaker.createMediaStreamSource(mic).connect(mix);                        // both voices go into the recording
    recorder = new MediaRecorder(mix.stream, { mimeType: "audio/webm;codecs=opus", audioBitsPerSecond: 96000 });
    recorder.ondataavailable = (e) => { if (e.data.size) p.chunks.push(e.data); };
    ear = new AudioContext({ sampleRate: 16000 });
    await ear.audioWorklet.addModule("mic.js");
  }
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/crm/${id}/call?language=${language}&voice=${voice}`);
  ws.binaryType = "arraybuffer";
  const stop = () => { for (const s of playing) s.stop(); playing.clear(); playAt = 0; };
  const speakText = (text) => { const u = new SpeechSynthesisUtterance(text); u.lang = language === "de" ? "de-DE" : "en-GB"; speechSynthesis.cancel(); speechSynthesis.speak(u); };
  p.send = (text) => { stop(); ws.send(JSON.stringify({ type: "text", text })); };
  p.hang = () => { p.text = "Ending the call …"; p.draw(); if (ws.readyState === 1) ws.send(JSON.stringify({ type: "end" })); };
  p.draw = () => drawCall(p);
  ws.onmessage = (e) => {
    if (e.data instanceof ArrayBuffer) {                                       // the agent's voice: 24 kHz PCM, played gapless
      const pcm = new Int16Array(e.data), buf = speaker.createBuffer(1, pcm.length, 24000), out = buf.getChannelData(0);
      for (let i = 0; i < pcm.length; i++) out[i] = pcm[i] / 32768;
      const s = speaker.createBufferSource(); s.buffer = buf; s.connect(meter);
      playAt = Math.max(playAt, speaker.currentTime + 0.05); s.start(playAt); playAt += buf.duration;
      playing.add(s); s.onended = () => playing.delete(s);
      return;
    }
    const m = JSON.parse(e.data);
    if (m.type === "ready") {
      p.text = m.voice ? "Speak now" : m.reason; p.typed = !m.voice; p.started = Date.now(); recorder?.start(1000);
      if (m.voice && ear) { const node = new AudioWorkletNode(ear, "mic"); node.port.onmessage = (x) => { if (ws.readyState === 1) ws.send(x.data); }; ear.createMediaStreamSource(mic).connect(node); }
    } else if (m.type === "state") p.state = m;
    else if (m.type === "interrupted") stop();
    else if (m.type === "say") speakText(m.text);
    else if (m.type === "notice") toast(m.text, true);
    else if (m.type === "saving") p.text = "Saving the result to the CRM …";
    else if (m.type === "done") p.done = m;
    p.draw();
  };
  ws.onclose = async () => {
    if (closed) return; closed = true;
    await new Promise((r) => setTimeout(r, Math.max(0, (playAt - speaker.currentTime) * 1000)));   // let the goodbye finish
    if (recorder && recorder.state !== "inactive") { const end = new Promise((r) => { recorder.onstop = r; }); recorder.stop(); await end; }
    mic?.getTracks().forEach((t) => t.stop()); ear?.close(); speaker.close(); clearInterval(p.timer);
    if (p.done && p.chunks.length && !p.typed) {
      const r = await fetch(`api/crm/calls/${p.done.call_id}/recording`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: new Blob(p.chunks) }).catch(() => null);
      if (!r?.ok) toast("The call is saved, but the recording is not.", true);
    }
    desk.phone = null;
    if (p.done) toast(`CRM updated: ${p.done.status}`); else toast("The call ended before anything was said.", true);
    await desk.refresh(true);
  };
  p.timer = setInterval(() => {
    const t = $("calltime"); if (t) { const s = Math.round((Date.now() - p.started) / 1000); t.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; }
    const a = new Uint8Array(meter.frequencyBinCount); meter.getByteTimeDomainData(a);
    document.querySelector(".orb")?.style.setProperty("--level", (1 + Math.max(...a.map((v) => Math.abs(v - 128))) / 160).toFixed(2));
  }, 90);
  p.draw();
}
function drawCall(p) {
  const live = $("live"); if (!live) return;
  if (!live.querySelector(".phone")) {
    const input = el("input", { placeholder: "Or type what the prospect says", ariaLabel: "What the prospect says" });
    live.replaceChildren(
      el("div", { className: "phone" }, el("div", { className: "orb" }), el("div", {}, el("b", {}, "Bella, AI assistant"), el("small", { id: "callstate" }), " ", el("small", { id: "calltime" })), el("button", { type: "button", className: "hang", onclick: () => p.hang() }, "Hang up")),
      el("div", { className: "goals", id: "goals" }), el("div", { className: "lines", id: "lines" }),
      el("form", { className: "typed", onsubmit: (e) => { e.preventDefault(); if (input.value.trim()) { p.send(input.value.trim()); input.value = ""; } } }, input, el("button", { className: "second" }, "Say it")));
  }
  $("callstate").textContent = p.text;
  const s = p.state, goal = (hit, text) => el("span", { className: "badge" + (hit ? " hit" : "") }, text);
  $("goals").replaceChildren(goal(s.objections.includes("canteen"), "Canteen objection"), goal(s.objections.includes("too_expensive"), "Price objection"),
    ...s.objections.filter((o) => !["canteen", "too_expensive"].includes(o)).map((o) => goal(true, OBJECTION[o] || o)), goal(!!s.booking, s.booking ? `${s.booking.kind} booked: ${s.booking.slot}` : "Tasting or demo booked"));
  $("lines").replaceChildren(...s.lines.map(line)); $("lines").scrollTop = 1e6;
}

window.addEventListener("beforeunload", (e) => { if (desk.phone) e.preventDefault(); });
