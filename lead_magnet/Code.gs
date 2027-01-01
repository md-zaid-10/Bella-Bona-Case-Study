/**
 * Lunch-Check 2027: page, lead list and automatic follow-up in one Google script.
 * This file is a template. Get the finished version at http://localhost:8000/lunch-check-setup.html
 *
 * TEST_MODE true:  the result email goes ONLY to you, no matter which address was entered.
 * TEST_MODE false: the result email goes to the person who asked for it.
 */
const TEST_MODE = true;
const SECRET = '__SECRET__';   // lets only your own app read the leads
const MAX_MAILS_A_DAY = 40;
const LEADS = ['id', 'created_at', 'name', 'company', 'email', 'headcount', 'role', 'phone', 'tasting', 'call', 'people', 'days', 'price', 'subsidy', 'cost_month', 'tax_month', 'language', 'ad', 'city', 'consent', 'consent_text', 'follow_up', 'test'];
const TASKS = ['due', 'company', 'contact', 'task', 'why', 'status'];

/** Run this once. It creates the two tabs and asks for permission to write them and to send you email. */
function setup() {
  if (SpreadsheetApp.getActive().getSheetByName('Tasks')) return;   // visitors could call this too, so it only works once
  sheet_('Leads', LEADS); sheet_('Tasks', TASKS);
  MailApp.sendEmail(me_(), 'Lunch-Check is ready', 'The sheet is set up. Next step: Deploy > New deployment > Web app > Who has access: Anyone.');
}

function doGet() {
  return HtmlService.createHtmlOutput(page_()).setTitle('Lunch-Check 2027').addMetaTag('viewport', 'width=device-width, initial-scale=1');
}

/** Your own app reads new leads here. */
function doPost(e) {
  let d = {};
  try { d = JSON.parse(e.postData.contents); } catch (err) { /* answered below */ }
  if (d.secret !== SECRET || SECRET.length < 20) return json_({ ok: false, error: 'not allowed' });
  const s = sheet_('Leads', LEADS), rows = s.getLastRow() > 1 ? s.getRange(2, 1, s.getLastRow() - 1, LEADS.length).getValues() : [];
  const known = {}; (d.known || []).forEach(function (x) { known[x] = true; });
  return json_({ ok: true, test: TEST_MODE, leads: rows.filter(function (r) { return r[0] && !known[r[0]]; }).slice(0, 100).map(function (r) {
    const o = {}; LEADS.forEach(function (k, i) { o[k] = r[i] instanceof Date ? r[i].toISOString() : typeof r[i] === 'string' ? r[i].replace(/^'/, '') : r[i]; }); return o;
  }) });
}

/** Called by the form. Everything is checked again here, and the result is calculated here, so nobody can send other texts through this page. */
function lead(x) {
  const t = function (v, n) { return String(v == null ? '' : v).replace(/[\r\n\t]+/g, ' ').trim().slice(0, n); }, n = function (v, a, b) { return Math.min(b, Math.max(a, Number(v) || a)); };
  const r = { id: t(x.id, 40), name: t(x.name, 100), company: t(x.company, 140), email: t(x.email, 160).toLowerCase(), headcount: Math.round(n(x.headcount, 1, 100000)), role: t(x.role, 60), phone: x.call === true ? t(x.phone, 40) : '',
    tasting: x.tasting === true, call: x.call === true, people: Math.round(n(x.people, 1, 1000)), days: Math.round(n(x.days, 1, 5)), price: n(x.price, 5, 20), subsidy: n(x.subsidy, 0, 7.8), language: x.language === 'en' ? 'en' : 'de',
    ad: t(x.ad, 20), city: t(x.city, 60), consent: x.consent === true, consent_text: t(x.consent_text, 400) };
  if (x.website) return { ok: true, test: TEST_MODE };   // filled in by a bot: say thanks, save nothing
  if (!/^[0-9a-f-]{36}$/.test(r.id) || !r.name || !r.company || !r.consent || !/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(r.email)) return { ok: false };
  if (/https?:|www\./i.test(r.name + r.company)) return { ok: false };
  const lock = LockService.getScriptLock(); lock.waitLock(15000);
  try {
    const cache = CacheService.getScriptCache();
    if (cache.get('id' + r.id)) return { ok: true, test: TEST_MODE };   // a double click is one lead
    const p = PropertiesService.getScriptProperties(), day = 'mails_' + Utilities.formatDate(new Date(), 'Europe/Berlin', 'yyyyMMdd'), sent = Number(p.getProperty(day) || 0);
    const y = lunch(r), due = workday_();
    r.created_at = Utilities.formatDate(new Date(), 'Europe/Berlin', "yyyy-MM-dd'T'HH:mm:ss"); r.cost_month = y.cost; r.tax_month = y.tax; r.test = TEST_MODE;
    if (cache.get('m' + r.email)) r.follow_up = 'This address already got an email in the last 6 hours';
    else if (sent >= MAX_MAILS_A_DAY || MailApp.getRemainingDailyQuota() < 5) r.follow_up = 'Daily email limit reached, please answer by hand';
    else {
      const subject = r.language === 'en' ? 'Your Lunch-Check result' : 'Ihr Ergebnis aus dem Lunch-Check';
      MailApp.sendEmail({ to: TEST_MODE ? me_() : r.email, subject: (TEST_MODE ? '[TEST] ' : '') + subject, body: (TEST_MODE ? 'Test mode: this email went only to you. Without test mode it would go to ' + r.email + '.\n\n' : '') + mailText(r), name: 'Lunch-Check (Prototyp)' });
      r.follow_up = TEST_MODE ? 'Test email sent to you' : 'Result email sent'; cache.put('m' + r.email, '1', 21600);
    }
    const task = r.call ? 'AI call back: qualify and book the tasting' : r.tasting ? 'Offer two tasting dates by email' : 'Check the fit, no further contact without a request';
    sheet_('Leads', LEADS).appendRow(LEADS.map(function (k) { return safe_(r[k]); }));
    sheet_('Tasks', TASKS).appendRow([due, r.company, r.name, task, r.headcount + ' people, ' + r.role, 'Open'].map(safe_));
    MailApp.sendEmail(me_(), 'New Lunch-Check lead: ' + r.company, r.name + ', ' + r.role + ', ' + r.headcount + ' people\nTask for ' + due + ': ' + task + '\n\n' + SpreadsheetApp.getActive().getUrl());
    p.setProperty(day, String(sent + 1)); cache.put('id' + r.id, '1', 21600);
    return { ok: true, test: TEST_MODE };
  } finally { lock.releaseLock(); }
}

function me_() { return Session.getEffectiveUser().getEmail(); }
function safe_(v) { return typeof v === 'string' && /^[=+\-@]/.test(v) ? "'" + v : v; }   // text from visitors never becomes a formula
function workday_() { const d = new Date(); do { d.setDate(d.getDate() + 1); } while (d.getDay() % 6 === 0); return Utilities.formatDate(d, 'Europe/Berlin', 'yyyy-MM-dd'); }
function json_(o) { return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON); }
function sheet_(name, head) {
  const ss = SpreadsheetApp.getActive(); let s = ss.getSheetByName(name);
  if (!s) { s = ss.insertSheet(name); s.appendRow(head); s.setFrozenRows(1); s.getRange(1, 1, 1, head.length).setFontWeight('bold'); }
  return s;
}

/* ---- the calculation, copied from the page ---- */
__CALC__
/* ---- the page ---- */
function page_() { return Utilities.newBlob(Utilities.base64Decode(PAGE.join(''))).getDataAsString('UTF-8'); }
const PAGE = __PAGE__;
