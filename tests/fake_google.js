// Runs the finished Google script with stand-ins for Google's services. Reads {script, calls} from stdin, answers with the results.
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
const sheets = {}, mails = [], cache = {}, props = {};
const sheet = (name) => ({ name, rows: [], appendRow(r) { this.rows.push(r.slice()); }, setFrozenRows() {}, getLastRow() { return this.rows.length; },
  getRange(a, b, h, w) { const t = this; return { setFontWeight() {}, getValues: () => t.rows.slice(a - 1, a - 1 + h).map((r) => r.slice(b - 1, b - 1 + w)) }; } });
const ss = { getSheetByName: (n) => sheets[n] || null, insertSheet: (n) => (sheets[n] = sheet(n)), getUrl: () => "https://sheet.example" };
const out = (s) => ({ text: s, setTitle() { return this; }, addMetaTag() { return this; }, setMimeType() { return this; } });
const world = { SpreadsheetApp: { getActive: () => ss }, MailApp: { sendEmail(a, b, c) { mails.push(typeof a === "string" ? { to: a, subject: b, body: c } : a); }, getRemainingDailyQuota: () => 100 }, Session: { getEffectiveUser: () => ({ getEmail: () => "owner@example.com" }) },
  CacheService: { getScriptCache: () => ({ get: (k) => cache[k] || null, put: (k, v) => { cache[k] = v; } }) }, PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => props[k] ?? null, setProperty: (k, v) => { props[k] = v; } }) },
  LockService: { getScriptLock: () => ({ waitLock() {}, releaseLock() {} }) }, ContentService: { createTextOutput: out, MimeType: { JSON: 1 } }, HtmlService: { createHtmlOutput: out },
  Utilities: { base64Decode: (s) => Buffer.from(s, "base64"), newBlob: (b) => ({ getDataAsString: () => b.toString("utf8") }), formatDate: (d, z, f) => f === "yyyyMMdd" ? d.toISOString().slice(0, 10).replace(/-/g, "") : d.toISOString().slice(0, f.length > 12 ? 19 : 10) } };
const names = Object.keys(world), run = new Function(...names, "calls", input.script + `
;const api = { setup, doGet, doPost, lead, lunch, mailText }; return calls.map(([f, x]) => { const r = api[f](f === "doPost" ? { postData: { contents: JSON.stringify(x) } } : x); return r && r.text !== undefined ? r.text : r; });`);
const results = run(...names.map((n) => world[n]), input.calls);
console.log(JSON.stringify({ results, mails, sheets: Object.fromEntries(Object.entries(sheets).map(([k, v]) => [k, v.rows])) }));
