"""Build 4: leads from the Lunch-Check page land in the CRM. Adds to the other builds and changes none of them.

Two ways in, one path after that:
  public page -> Google script (sheet, email, task) -> pull() reads new rows every minute -> receive()
  local page  -> POST /api/leads (for testing, nothing is emailed)                        -> receive()
"""
import base64
import json
import logging
import re
import secrets
import threading
from datetime import date, timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator

from . import ads, crm, outreach
from .config import ROOT
from .net import client
from .store import pool

log = logging.getLogger("leads")
router = APIRouter(prefix="/api/leads")
SETTINGS = ROOT / "data" / "lunch_check.json"
SCHEMA = """CREATE TABLE IF NOT EXISTS leads (
  id uuid PRIMARY KEY, company_id uuid, data jsonb NOT NULL, ad int, origin text NOT NULL, test boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now());"""
VALUE, EXTRA, MAX, FLAT, WEEKS = 4.70, 3.10, 7.80, .25 * 1.055, 44  # the same numbers as in static/lunch-check.html, compared by a test
_stop, _lock = threading.Event(), threading.Lock()
state = {"problem": "", "last": ""}


def init() -> None:
    with pool.connection() as c:
        c.execute(SCHEMA)


def lunch(people: int, days: int, price: float, subsidy: float) -> dict:
    """Monthly cost of a meal subsidy in 2027. Flat tax is due on what employees pay less than the official meal value."""
    r2 = lambda x: int((x + 1e-9) * 100 + .5) / 100
    half = lambda x: int(x + .5)
    price = r2(price)
    subsidy = r2(min(subsidy, price, MAX))
    pays = r2(price - subsidy)
    taxed = r2(max(0, VALUE - pays))
    meals = half(people * days * WEEKS / 12)
    tax = half(meals * taxed * FLAT)
    return {"price": price, "subsidy": subsidy, "pays": pays, "taxed": taxed, "meals": meals, "tax": tax, "cost": half(meals * subsidy) + tax, "best": r2(max(0, min(MAX, price - VALUE)))}


class Lead(BaseModel):
    id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    name: str = Field(min_length=1, max_length=100)
    company: str = Field(min_length=1, max_length=140)
    email: str = Field(max_length=160, pattern=r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
    headcount: int = Field(ge=1, le=100_000)
    role: str = Field("", max_length=60)
    phone: str = Field("", max_length=40)
    tasting: bool = False
    call: bool = False
    people: int = Field(80, ge=1, le=1000)
    days: int = Field(3, ge=1, le=5)
    price: float = Field(9.2, ge=5, le=20)
    subsidy: float = Field(4.5, ge=0, le=7.8)
    language: Literal["de", "en"] = "de"
    ad: str = Field("", max_length=20)
    city: str = Field("", max_length=60)
    consent: Literal[True]
    consent_text: str = Field("", max_length=400)
    website: str = Field("", max_length=200)  # a field people do not see; only bots fill it in
    follow_up: str = Field("", max_length=200)
    created_at: str = Field("", max_length=40)

    @field_validator("phone", "ad", "company", "name", "city", mode="before")
    @classmethod
    def text(cls, v):  # a sheet turns "0911 ..." or "12" into numbers
        return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


ROLES = {"Office management": "Office Management", "HR / People": "HR / Personal", "Finance": "Finanzen", "Managing director": "Geschäftsführung", "Facility / Workplace": "Facility / Workplace", "Procurement": "Einkauf"}


def workday() -> str:
    d = date.today() + timedelta(days=1)
    while d.weekday() > 4:
        d += timedelta(days=1)
    return d.isoformat()


def receive(x: Lead, origin: str, test: bool) -> str:
    """One lead becomes one CRM record with its consent, a task and a date. The same lead twice stays one."""
    with _lock:
        with pool.connection() as c:
            old = c.execute("SELECT company_id FROM leads WHERE id=%s", (x.id,)).fetchone()
        if old:
            return str(old["company_id"])
        r, n = lunch(x.people, x.days, x.price, x.subsidy), re.sub(r"\D", "", x.ad)
        ad = int(n[:9]) if n else None
        consent = ["email"] + (["ai_call"] if x.call and x.phone else [])
        contact, person = {"email": x.email, "phone": x.phone, "linkedin": ""}, {"name": x.name, "role": ROLES.get(x.role, x.role or "Anfrage")}
        ask = {k: getattr(x, k) for k in ("people", "days", "tasting", "call", "follow_up", "consent_text", "created_at")} | r | {"ad": ad}
        wish = f"{x.people} people, {x.days} days a week, {x.price:.2f} euros per meal, company pays {x.subsidy:.2f} euros"
        signal = {"type": "inbound", "label": "Asked for a Lunch-Check result", "evidence": wish, "url": ""}
        source = "the Lunch-Check" + (f", ad AD-{ad:03d}" if ad else "")
        city = x.city or outreach.conf()["launch_city"]
        known = crm.find(x.company, city, test)
        if known:  # already in the CRM, for example from the map: add the request, keep the rest
            cid, d = str(known["id"]), known["data"]
            crm.update(cid, data={**d, "contacts": {**(d.get("contacts") or {}), **{k: v for k, v in contact.items() if v}}, "decision_maker": person, "lead": ask,
                                  "signals": [signal, *[s for s in d.get("signals") or [] if s["type"] != "inbound"]]}, consent=sorted({*known["consent"], *consent}))
        else:
            cid = crm.add({"name": x.company, "industry": "Inbound", "city": city, "address": "", "location_type": "approximate area", "employees": x.headcount, "canteen": {"value": "Unknown", "status": "unknown"},
                           "signals": [signal], "decision_maker": person, "contacts": contact, "website": "", "about": "", "lead": ask}, source, is_test=test, consent=consent, language=x.language)
            outreach.begin(cid)
        task = "AI call back: qualify and book the tasting" if "ai_call" in consent else "Offer two tasting dates by email" if x.tasting else "Check the fit, no contact without a request"
        crm.update(cid, next_step=task, next_step_date=workday())
        crm.note(cid, "Visitor", f"Lunch-Check: {wish}. Consent given for email" + (" and an AI call" if "ai_call" in consent else ""))
        crm.note(cid, "System", f"Follow-up: {x.follow_up or 'local test, no email sent'}. Task for {workday()}: {task}")
        with pool.connection() as c:
            c.execute("INSERT INTO leads (id, company_id, data, ad, origin, test) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", (x.id, cid, Jsonb(ask), ad, origin, test))
        return cid


def by_ad() -> list[dict]:
    """Which ad brought how many leads: the real results of Build 3."""
    with pool.connection() as c:
        rows = c.execute("SELECT l.ad, a.angle, a.copy->>'headline' AS headline, count(*) AS leads, bool_and(l.test) AS test FROM leads l LEFT JOIN ads a ON a.n=l.ad WHERE l.company_id IN (SELECT id FROM crm_companies) GROUP BY 1,2,3 ORDER BY leads DESC, l.ad NULLS LAST").fetchall()
    return [{"ad": f"AD-{r['ad']:03d}" if r["ad"] else "", "headline": r["headline"] or ("Ad not found" if r["ad"] else "Direct visit"), "leads": r["leads"], "test": r["test"]} for r in rows]


# ---------------------------------------------------------------- the Google side
def settings() -> dict:
    """Link and secret of the Google script, kept outside the code. The secret is created once, on this computer."""
    s = json.loads(SETTINGS.read_text()) if SETTINGS.is_file() else {}
    if len(s.get("secret", "")) < 20:
        s = {"url": "", **s, "secret": secrets.token_urlsafe(30)}
        save(s)
    return s


def save(s: dict) -> None:
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=1))
    SETTINGS.chmod(0o600)


def page() -> str:
    """The page as one file, with its fonts inside, so that it loads nothing from other websites."""
    html = (ROOT / "static" / "lunch-check.html").read_text(encoding="utf-8")
    return re.sub(r"url\((vendor/[\w-]+\.woff2)\)", lambda m: "url(data:font/woff2;base64," + base64.b64encode((ROOT / "static" / m[1]).read_bytes()).decode() + ")", html)


def script() -> str:
    """The finished Google script: template, calculation, page and secret in one text to paste."""
    html, code = page(), (ROOT / "lead_magnet" / "Code.gs").read_text(encoding="utf-8")
    calc = re.search(r'<script id="calc">\n(.*?)</script>', html, re.S)[1]
    b64 = base64.b64encode(html.encode()).decode()
    lines = ",\n".join(f"'{b64[i:i + 4000]}'" for i in range(0, len(b64), 4000))
    return code.replace("__CALC__", calc).replace("__PAGE__", f"[\n{lines}\n]").replace("__SECRET__", settings()["secret"])


def pull() -> int:
    """Fetches new rows from the sheet. A row that cannot be read is skipped and reported, the others still arrive."""
    s = settings()
    if not s["url"]:
        return 0
    with pool.connection() as c:
        known = [str(r["id"]) for r in c.execute("SELECT id FROM leads WHERE origin='sheet' ORDER BY created_at DESC LIMIT 1000")]
    try:
        with client(25) as c:
            r = c.post(s["url"], json={"secret": s["secret"], "known": known}, follow_redirects=True)
            r.raise_for_status()
            d = r.json()
        if not d.get("ok"):
            raise ValueError("the script refused the request. Paste the newest script and deploy it again")
    except (httpx.HTTPError, ValueError) as e:
        state["problem"] = f"The Google Sheet could not be read: {str(e)[:160]}"
        log.warning(state["problem"])
        return 0
    n, state["problem"] = 0, ""
    for row in d.get("leads", []):
        try:
            receive(Lead(**{k: v for k, v in row.items() if k in Lead.model_fields and v != ""}), "sheet", d.get("test") is not False)
            n += 1
        except ValueError as e:
            state["problem"] = "One row in the sheet could not be read. Please check it there."
            log.warning("Lead row skipped: %s", type(e).__name__)
    return n


def watch() -> None:
    """Looks for new leads every minute, as long as a link is saved. An error never stops the app."""
    def loop():
        while not _stop.wait(60):
            try:
                pull()
            except Exception:
                log.exception("Reading new leads failed")
    _stop.clear()
    threading.Thread(target=loop, daemon=True, name="leads").start()


def stop() -> None:
    _stop.set()


# ---------------------------------------------------------------- web API
@router.post("")
def local_lead(x: Lead):
    """The page opened on this computer. Always a test: nothing is emailed."""
    if not x.website:
        receive(x, "local", True)
    return {"ok": True, "test": True}


@router.get("")
def overview():
    s = settings()
    return {"url": s["url"], "problem": state["problem"], "ads": by_ad()}


@router.post("/check")
def check_now():
    return {"new": pull(), "problem": state["problem"]}


@router.get("/script")
def finished_script():
    return Response(script(), media_type="text/plain; charset=utf-8")


class Link(BaseModel):
    url: str = Field(max_length=300)


@router.put("/link")
def save_link(x: Link):
    url = x.url.strip()
    if not re.fullmatch(r"https://script\.google\.com/macros/s/[\w-]{20,}/exec", url):
        raise HTTPException(422, "This is not the web app link. It starts with https://script.google.com/macros/s/ and ends with /exec.")
    save({**settings(), "url": url})
    return {"new": pull(), "problem": state["problem"]}
