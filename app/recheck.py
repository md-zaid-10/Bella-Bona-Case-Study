"""Second look before anything is shown. Every fact is compared with the text it came from,
and facts that do not hold up are removed. AI texts may only say what the facts support."""
import re

from . import jobs, website
from .scoring import fold
from .sources import distance_km

# "for companies with more than 50 employees" describes customers, not the company itself
ABOUT_OTHERS = re.compile(r"(?:unternehmen|betrieben?|firmen|kunden|arbeitgebern?|mandanten|kmu|organisationen|companies|clients|businesses)\s+"
                          r"(?:mit|ab|von|bis|with|of|from|zwischen)\b[^.!?]{0,40}$|\b(?:ab|bis zu|je|pro|up to)\s+$", re.I)
NO_PERSON = re.compile(r"(?:ung|heit|keit|schaft|politik|geschichte|kultur|leitung|kontakt|service|nummer|adresse|recht|straße|strasse|"
                       r"platz|haus|philosophie|leitbild|team|news|karriere|presse|management|vertrieb|technik|gruppe|daten|schutz)$", re.I)
CANTEEN_GONE = re.compile(r"(?:keine|ohne(?: eigene)?|geschlossen\w*)\s+(?:\w+\s+){0,2}(?:kantine|betriebsrestaurant)|"
                          r"(?:kantine|betriebsrestaurant)\s+(?:\w+\s+){0,3}(?:geschlossen|entfällt|schließt)|no (?:\w+ )?canteen", re.I)
GENERIC = {"gmbh", "group", "gruppe", "holding", "deutschland", "germany", "service", "services", "partner", "gesellschaft",
           "steuerberatung", "steuerberater", "rechtsanwaelte", "ingenieure", "ingenieurbuero", "beratung", "versicherung", "bank"}


def _name_words(name: str) -> list[str]:
    words = re.findall(r"[a-z0-9]{3,}", fold(name))
    return [w for w in words if w not in GENERIC] or words


def _is_company_page(co: dict, texts: str) -> bool:
    words = _name_words(co["name"]) + _name_words(co.get("legal_name") or "")
    hay = fold(texts) + " " + re.sub(r"[^a-z0-9]", "", fold(co["domain"]))
    return any(w in hay for w in words)


def _quoted(evidence: str, text: str) -> bool:
    quote = evidence.strip("… ").strip()
    return bool(quote) and quote in text


def check_facts(co: dict, place: dict, radius: float) -> None:
    """Sets co['checks'] and removes facts that fail."""
    checks: list[dict] = []

    def note(fact: str, ok: bool, text: str):
        checks.append({"fact": fact, "ok": ok, "text": text})

    pages = website.pages_of(co["website"]) if co.get("website_read") else {}
    texts = {p["url"]: p["text"] for p in pages.values()}
    for ad in co["job_ads"][:2]:
        try:
            texts[jobs.job_url(ad["ref"])] = jobs.job_text(ad["ref"])
        except Exception:
            pass
    from_site = {p["url"] for p in pages.values()}

    if pages:
        if _is_company_page(co, " ".join(p["text"] for p in pages.values())):
            note("Website", True, f"{co['domain']} names this company")
        else:
            note("Website", False, f"{co['domain']} does not mention the company, so its facts were not used")
            co.update(website_read=False, about="", decision_maker=None)
            co["signals"] = [s for s in co["signals"] if s["url"] not in from_site]
            if (co.get("canteen_found") or {}).get("url") in from_site:
                co["canteen_found"] = None
            if (co.get("employees_evidence") or {}).get("url") in from_site:
                _drop_headcount(co)

    evidence = co.get("employees_evidence")
    if co["employees"] and evidence and evidence["value"] == co["employees"]:
        text = texts.get(evidence["url"], "")
        groups = re.findall(r".{1,3}(?=(?:.{3})*$)", str(co["employees"]))  # 1100 -> 1 | 100
        digits = re.search(r"(?<!\d)" + r"[.,\s]?".join(groups) + r"(?!\d)", evidence["evidence"])
        before = evidence["evidence"][:digits.start()] if digits else ""
        if not digits or not _quoted(evidence["evidence"], text):
            note("Headcount", False, f"{co['employees']:,} was not found again in the source")
            _drop_headcount(co)
        elif ABOUT_OTHERS.search(before):
            note("Headcount", False, f"{co['employees']:,} describes other companies, not this one")
            _drop_headcount(co)
        else:
            note("Headcount", True, f"{co['employees']:,} is stated by the company")
    elif co["employees"]:
        note("Headcount", True, f"{co['employees']:,} according to Wikidata")

    person = co.get("decision_maker")
    if person:
        words = [w for w in person["name"].split() if not w.endswith(".")]
        if len(words) < 2 or any(NO_PERSON.search(w) for w in words):
            note("Contact", False, f"“{person['name']}” is not a person's name")
            co["decision_maker"] = None
        elif person["name"] not in texts.get(person["url"], ""):
            note("Contact", False, f"{person['name']} was not found again in the legal notice")
            co["decision_maker"] = None
        else:
            note("Contact", True, f"{person['name']} is named in the legal notice")

    found = co.get("canteen_found")
    if found:
        if not _quoted(found["evidence"], texts.get(found["url"], "")):
            note("Canteen", False, "The quoted sentence was not found again")
            co["canteen_found"] = None
        elif found["value"] == "yes" and CANTEEN_GONE.search(found["evidence"]):
            note("Canteen", True, "Corrected: the sentence says there is no canteen")
            co["canteen_found"] = {**found, "value": "no"}
        else:
            note("Canteen", True, "The quoted sentence is on the page")

    kept = []
    for s in co["signals"]:
        if s["type"] in ("job_ad_office_hr", "many_open_jobs") or _quoted(s["evidence"], texts.get(s["url"], "")):
            kept.append(s)
        else:
            note("Signal", False, f"{s['label']}: the quoted sentence was not found again")
    co["signals"] = kept
    if co.get("job_signal"):
        note("Signal", True, f"Job ad published {co['job_signal']['date']}")
    website_signals = [s for s in kept if s["type"] not in ("job_ad_office_hr", "many_open_jobs")]
    if website_signals:
        note("Signal", True, f"{len(website_signals)} quoted sentence{'s' if len(website_signals) > 1 else ''} found on the website")

    km = distance_km(co["lat"], co["lon"], place["lat"], place["lon"])
    co["outside"] = km > radius * 1.02
    note("Location", not co["outside"], f"{km:.1f} km from the centre of {place['name']}")
    co["size_proven"] = bool(co["employees"])
    co["checks"] = checks


def _drop_headcount(co: dict) -> None:
    co["employees"], co["employees_source"] = co.get("employees_wikidata"), "Wikidata" if co.get("employees_wikidata") else ""
    co["employees_evidence"] = None
    co.pop("headcount_conflict", None)


# ---------------------------------------------------------------- AI texts
CLAIMS = [  # words in the AI text -> what must be true in the facts
    ("a canteen", re.compile(r"\bcanteen\b", re.I), lambda c, t: c["canteen"]["value"] != "Unknown"),
    ("growth", re.compile(r"\b(?:growing|growth|expanding|expansion)\b", re.I),
     lambda c, t: bool(t & {"growing", "new_site", "many_open_jobs"}) or c.get("open_jobs", 0) >= 3),
    ("hiring", re.compile(r"\b(?:hiring|recruiting|job ads?|open positions)\b", re.I),
     lambda c, t: c.get("open_jobs", 0) > 0 or bool(t & {"hiring_office_hr", "growing"})),
    ("a new or moved site", re.compile(r"\b(?:office move|moved|relocat\w+|new (?:office|site|headquarters))\b", re.I), lambda c, t: "new_site" in t),
    ("benefits", re.compile(r"\bbenefits\b", re.I), lambda c, t: "benefits" in t or c["canteen"]["value"] == "Probably not"),
]
HEDGED = re.compile(r"\b(?:no|not|without|lacks?|lacking|unknown|unclear|unconfirmed|missing|absence|limited|insufficient|unproven|if|whether|unavailable|unspecified)\b", re.I)


def unsupported(co: dict, text: str) -> str:
    """Names the first thing in an AI text that the facts do not support, or returns ''."""
    known = [n for n in (co.get("employees"), co.get("open_jobs"), co.get("rule_score")) if n]
    source_text = " ".join([co.get("about", ""), co["name"], *(s["evidence"] + s["label"] for s in co["signals"])])
    for m in re.finditer(r"\d[\d.,]*", text):
        raw = m[0].strip(".,")
        n = float(re.sub(r"[.,](?=\d{3}\b)", "", raw).replace(",", ".") or 0)
        rounded = any(0.8 * k <= n <= 1.05 * k for k in known)
        if not rounded and raw not in source_text:
            return f"the number {raw}"
    types = {s["type"] for s in co["signals"]}
    for sentence in re.split(r"(?<=[.!?;])\s+|,\s+(?=but|though|although|while)", text):
        if HEDGED.search(sentence):
            continue
        for label, words, supported in CLAIMS:
            if words.search(sentence) and not supported(co, types):
                return label
    return ""


def check_ai(co: dict, plain_text: str) -> bool:
    """True if the AI judgement may be used. Otherwise it is removed completely."""
    if co["ai_fit"] is None:
        return False
    problem = unsupported(co, co["ai_reason"]) or (co["description_by"] == "AI" and unsupported(co, co["description"]))
    if not problem:
        co["checks"].append({"fact": "AI text", "ok": True, "text": "Says only what the facts support"})
        return True
    co["checks"].append({"fact": "AI text", "ok": False, "text": f"Rejected: it mentioned {problem}, which no source supports" + (". Its lower score still counts" if co["ai_fit"] < co["rule_score"] else "")})
    co.update(ai_limit=co["ai_fit"], ai_fit=None, ai_reason="", description=plain_text, description_by="rules")
    return False
