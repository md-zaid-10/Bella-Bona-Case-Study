"""The CRM in Postgres: companies, draft steps, calls and a log. Optionally mirrored to a Google Sheet of your own."""
import csv
import io
import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import httpx
from psycopg.types.json import Jsonb

from .store import pool

log = logging.getLogger("crm")
_sheet = ThreadPoolExecutor(1)
SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_companies (
  id uuid PRIMARY KEY, name text NOT NULL, is_test boolean NOT NULL DEFAULT false, source text NOT NULL DEFAULT '', data jsonb NOT NULL,
  run int NOT NULL DEFAULT 0, language text NOT NULL DEFAULT 'de', consent jsonb NOT NULL DEFAULT '[]', channels jsonb NOT NULL DEFAULT '[]',
  stage text NOT NULL DEFAULT 'channels',            -- channels | writing | approval | ready | failed
  status text NOT NULL DEFAULT 'New', next_step text NOT NULL DEFAULT 'Choose the channels', next_step_date text NOT NULL DEFAULT '',
  call_summary text NOT NULL DEFAULT '', objections text NOT NULL DEFAULT '', error text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS crm_steps (
  company_id uuid NOT NULL REFERENCES crm_companies(id) ON DELETE CASCADE, step text NOT NULL, position int NOT NULL, day int NOT NULL,
  channel text NOT NULL, purpose text NOT NULL DEFAULT '', subject text NOT NULL DEFAULT '', body text NOT NULL DEFAULT '', gist text NOT NULL DEFAULT '',
  issues jsonb NOT NULL DEFAULT '[]', status text NOT NULL DEFAULT 'draft', note text NOT NULL DEFAULT '', writer text NOT NULL DEFAULT '',
  PRIMARY KEY (company_id, step));                   -- status: draft | approved | rejected | rewrite
CREATE TABLE IF NOT EXISTS crm_calls (
  id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES crm_companies(id) ON DELETE CASCADE, started_at timestamptz NOT NULL DEFAULT now(),
  seconds int NOT NULL DEFAULT 0, engine text NOT NULL DEFAULT '', transcript jsonb NOT NULL DEFAULT '[]', facts jsonb NOT NULL DEFAULT '{}',
  objections jsonb NOT NULL DEFAULT '[]', booking jsonb, result jsonb NOT NULL DEFAULT '{}', recording text NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS crm_log (
  id bigserial PRIMARY KEY, company_id uuid NOT NULL REFERENCES crm_companies(id) ON DELETE CASCADE,
  at timestamptz NOT NULL DEFAULT now(), who text NOT NULL, text text NOT NULL);
"""
STATUSES = ["New", "Draft ready", "Approved", "Tasting booked", "Demo booked", "Follow up", "Not interested"]
FIELDS = {"run", "language", "consent", "channels", "stage", "status", "next_step", "next_step_date", "call_summary", "objections", "error", "data"}


def init() -> None:
    with pool.connection() as c:
        c.execute(SCHEMA)
        c.execute("UPDATE crm_companies SET stage='failed', error='The app was stopped while writing.' WHERE stage='writing'")


def find(name: str, city: str, is_test: bool = False) -> dict | None:
    """One record per company and city: offices of the same firm in two cities are two contacts."""
    with pool.connection() as c:
        return c.execute("SELECT * FROM crm_companies WHERE name=%s AND is_test=%s AND coalesce(data->>'city','')=%s ORDER BY created_at LIMIT 1", (name, is_test, city)).fetchone()


def add(data: dict, source: str, is_test: bool = False, consent: list | None = None, language: str = "de") -> str:
    if old := find(data["name"], data.get("city") or "", is_test):
        return str(old["id"])
    with pool.connection() as c:
        cid = str(uuid.uuid4())
        c.execute("INSERT INTO crm_companies (id, name, is_test, source, data, consent, language) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                  (cid, data["name"], is_test, source, Jsonb(data), Jsonb(consent or []), language))
    note(cid, "System", f"Added from {source}")
    return cid


def update(cid: str, **fields) -> None:
    assert set(fields) <= FIELDS
    sets = ", ".join(f"{k}=%s" for k in fields)
    values = [Jsonb(v) if k in ("consent", "channels", "data") else v for k, v in fields.items()]
    with pool.connection() as c:
        c.execute(f"UPDATE crm_companies SET {sets}, updated_at=now() WHERE id=%s", (*values, cid))
    if fields.keys() & {"status", "next_step", "call_summary"}:
        _mirror(cid)


def note(cid: str, who: str, text: str) -> None:
    with pool.connection() as c:
        c.execute("INSERT INTO crm_log (company_id, who, text) VALUES (%s,%s,%s)", (cid, who, text[:500]))


def get(cid: str) -> dict | None:
    with pool.connection() as c:
        return c.execute("SELECT * FROM crm_companies WHERE id=%s", (cid,)).fetchone()


def everyone() -> list[dict]:
    with pool.connection() as c:
        return c.execute("SELECT * FROM crm_companies ORDER BY is_test DESC, (data->>'rank')::int NULLS LAST, created_at").fetchall()


def remove(cid: str) -> None:
    with pool.connection() as c:
        c.execute("DELETE FROM crm_companies WHERE id=%s", (cid,))


def steps(cid: str) -> list[dict]:
    with pool.connection() as c:
        return c.execute("SELECT * FROM crm_steps WHERE company_id=%s ORDER BY position", (cid,)).fetchall()


def replace_steps(cid: str, rows: list[dict]) -> None:
    with pool.connection() as c, c.transaction():
        c.execute("DELETE FROM crm_steps WHERE company_id=%s", (cid,))
        for i, r in enumerate(rows):
            c.execute("INSERT INTO crm_steps (company_id, step, position, day, channel, purpose) VALUES (%s,%s,%s,%s,%s,%s)",
                      (cid, r["step"], i, r["day"], r["channel"], r["purpose"]))


def update_step(cid: str, step: str, **f) -> None:
    assert set(f) <= {"subject", "body", "gist", "issues", "status", "note", "writer"}
    values = [Jsonb(v) if k == "issues" else v for k, v in f.items()]
    with pool.connection() as c:
        c.execute(f"UPDATE crm_steps SET {', '.join(k + '=%s' for k in f)} WHERE company_id=%s AND step=%s", (*values, cid, step))


def log_of(cid: str) -> list[dict]:
    with pool.connection() as c:
        return c.execute("SELECT at, who, text FROM crm_log WHERE company_id=%s ORDER BY id DESC LIMIT 60", (cid,)).fetchall()


def save_call(cid: str, **f) -> str:
    call_id = str(uuid.uuid4())
    with pool.connection() as c:
        c.execute("""INSERT INTO crm_calls (id, company_id, seconds, engine, transcript, facts, objections, booking, result)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                  (call_id, cid, f["seconds"], f["engine"], Jsonb(f["transcript"]), Jsonb(f["facts"]), Jsonb(f["objections"]),
                   Jsonb(f["booking"]) if f["booking"] else None, Jsonb(f["result"])))
    return call_id


def calls(cid: str) -> list[dict]:
    with pool.connection() as c:
        return c.execute("SELECT * FROM crm_calls WHERE company_id=%s ORDER BY started_at DESC", (cid,)).fetchall()


def call(call_id: str) -> dict | None:
    with pool.connection() as c:
        return c.execute("SELECT * FROM crm_calls WHERE id=%s", (call_id,)).fetchone()


def set_recording(call_id: str, file: str) -> None:
    with pool.connection() as c:
        c.execute("UPDATE crm_calls SET recording=%s WHERE id=%s", (file, call_id))


COLUMNS = ["company", "contact", "role", "city", "score", "channel_consent", "status", "next_step", "next_step_date", "call_summary", "objections", "updated_at"]


def row(c: dict) -> dict:
    d = c["data"]
    person = d.get("decision_maker") or {}
    return {"company": ("TEST " if c["is_test"] else "") + c["name"], "contact": person.get("name", ""), "role": person.get("role", ""),
            "city": d.get("city", ""), "score": d.get("score", ""), "channel_consent": ", ".join(c["consent"]), "status": c["status"],
            "next_step": c["next_step"], "next_step_date": c["next_step_date"], "call_summary": c["call_summary"], "objections": c["objections"],
            "updated_at": c["updated_at"].astimezone().strftime("%Y-%m-%d %H:%M:%S")}


def to_csv() -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, COLUMNS)
    w.writeheader()
    for c in everyone():
        w.writerow({k: "'" + v if isinstance(v, str) and v[:1] in tuple("=+-@\t") else v for k, v in row(c).items()})
    return "\ufeff" + buf.getvalue()


def _mirror(cid: str) -> None:
    """Copies the row to your own Google Sheet, only if SHEET_WEBHOOK_URL is set in .env."""
    url = os.getenv("SHEET_WEBHOOK_URL")
    if not url:
        return
    payload = {"kind": "crm", "secret": os.getenv("SHEET_WEBHOOK_SECRET", ""), "row": row(get(cid))}

    def push():
        try:
            r = httpx.post(url, json=payload, timeout=20, follow_redirects=True)
            ok = r.status_code == 200 and r.json().get("ok") is True
        except (httpx.HTTPError, ValueError):
            ok = False
        if not ok:
            log.warning("The Google Sheet did not accept the row. It is safe in Postgres.")
    _sheet.submit(push)


# ---------------------------------------------------------------- invented companies for testing
def _signal(kind, label, evidence):
    return {"type": kind, "label": label, "evidence": evidence, "url": ""}


TEST_COMPANIES = [
    {"name": "Testfirma Noris Software GmbH", "industry": "Tech", "city": "Nürnberg", "address": "Teststraße 12, 90402 Nürnberg", "location_type": "mapped",
     "employees": 180, "canteen": {"value": "Unknown"}, "open_jobs": 7, "score": 84, "about": "Invented company: software for warehouses.",
     "decision_maker": {"name": "Erika Mustermann", "role": "Personalleiterin"},
     "contacts": {"email": "info@noris-software.example", "phone": "030 23125 014", "linkedin": "https://www.linkedin.com/company/example"},
     "signals": [_signal("job_ad_office_hr", "Current job ad for an office or HR role", "Office Manager (m/w/d), published 2026-12-20"),
                 _signal("growing", "Says it is growing", "Wir wachsen und suchen Verstärkung für unser Team")]},
    {"name": "Testwerk Pegnitz Metall AG", "industry": "Industrial", "city": "Nürnberg", "address": "Musterweg 80, 90441 Nürnberg", "location_type": "mapped",
     "employees": 650, "canteen": {"value": "Yes"}, "open_jobs": 0, "score": 61, "about": "Invented company: metal parts in two shifts.",
     "decision_maker": {"name": "Max Beispiel", "role": "Kaufmännischer Leiter"}, "contacts": {"email": "", "phone": "030 23125 027", "linkedin": ""},
     "signals": [_signal("new_site", "New, larger or moved site", "Unser neuer Standort in Nürnberg eröffnet im Frühjahr")]},
    {"name": "Beispiel Burgblick Steuerberatung Partner", "industry": "Professional services", "city": "Fürth", "address": "", "location_type": "approximate area",
     "employees": 75, "canteen": {"value": "Probably not"}, "open_jobs": 1, "score": 72, "about": "Invented company: tax advice for medium-sized firms.",
     "decision_maker": None, "contacts": {"email": "kontakt@burgblick.example", "phone": "030 23125 033", "linkedin": ""},
     "signals": [_signal("benefits", "Advertises employee benefits", "Unsere Benefits: JobRad und Essenszuschuss")]},
]
TEST_CONSENT = [[], [], ["email", "ai_call"]]  # the third one asked for contact through the lunch calculator (invented)


def add_test_data(language: str) -> list[str]:
    return [add({**d, "is_test": True}, "invented test data", True, consent, language) for d, consent in zip(TEST_COMPANIES, TEST_CONSENT)]
