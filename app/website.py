"""Reads a company's own website: legal notice, careers and about pages.
Every fact keeps the page it came from. Nothing is guessed here."""
import json
import re
import time
from collections import Counter
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from .cache import cached_json, key, put
from .config import USER_AGENT
from .net import client, fetch_page

SITE_SECONDS = 10  # no further pages are requested from one site after this
PAGES = {  # page kind -> words in the link text or address
    "legal": r"impressum|imprint|legal-notice|anbieterkennzeichnung",
    "careers": r"karriere|career|stellenangebot|stellenanzeige|\bjobs?\b|arbeiten-bei|bewerb",
    "about": r"ueber-uns|über uns|uber-uns|about|unternehmen\b|company",
}
SIGNALS = {
    "hiring_office_hr": ("Hiring for office or HR roles",
        r"\b(office[- ]?manager|personalreferent|personalsachbearbeit|personalleit|hr[- ](?:business partner|manager|generalist)"
        r"|people (?:&|and) culture|teamassisten[zt]|facility[- ]?manager|empfangsmitarbeit)\w*"),
    "new_site": ("New, larger or moved site",
        r"\b(neue[nrms]? (?:standort|firmensitz|bürogebäude|hauptsitz|firmenzentrale|büroräume)|umzug in|umgezogen"
        r"|standorterweiterung|neubau (?:des|unser|am)|new (?:office|headquarters))\w*"),
    "benefits": ("Advertises employee benefits",
        r"\b(essens(?:zuschuss|geld|gutschein)|mitarbeiter-?benefits|corporate benefits|zusatzleistungen|jobrad|obstkorb"
        r"|unsere benefits|deine benefits|ihre benefits)\w*"),
    "growing": ("Says it is growing",
        r"\b(wir wachsen|starkes wachstum|wachsendes team|verstärkung für unser|we are growing|we're growing)\w*"),
}
HEADCOUNT = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[.,\s]\d{3})+|\d{2,6})\s*\+?\s*(?:\w+\s){0,1}?"
    r"(Mitarbeiter(?:innen|:innen|\*innen|_innen)?|Mitarbeitende[nr]?|Beschäftigte[nr]?|employees)\b", re.I)
CANTEEN_YES = re.compile(r"\b(kantine|betriebsrestaurant|mitarbeiterrestaurant|betriebsgastronomie|casino für mitarbeit|canteen)\w*", re.I)
CANTEEN_NO = re.compile(r"\b(essenszuschuss|essensgutschein|essensgeld|restaurantgutschein|lunch[- ]?(?:gutschein|zuschuss|voucher))\w*", re.I)
NAME = r"((?:(?:Prof|Dr|Dipl)\.?[-\w.]*\s+){0,3}[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?(?:\s+[A-ZÄÖÜ]\.)?(?:\s+(?:von|van|de))?\s+[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?)"
LEADER = re.compile(
    r"(Geschäftsführer(?:in|:in|innen)?|Geschäftsführung|Geschäftsführende[rn]? Gesellschafter(?:in)?|Vorstandsvorsitzende[r]?|Vorstand"
    r"|Managing Directors?|CEO)\b\s*(?:\([^)]{0,30}\))?\s*[:\-–]?\s*" + NAME)
NOT_NAMES = re.compile(r"(gmbh|straße|strasse|register|gericht|telefon|sitz|umsatz|vertret|gesellschaft|nürnberg|kontakt|aufsicht|inhalt|verantwort|unser|deutsch)", re.I)
ADDRESS = re.compile(r"([A-ZÄÖÜ][A-Za-zäöüß.\-]+(?:\s[A-ZÄÖÜa-zäöüß.\-]+){0,3}\s\d{1,4}\s?[a-zA-Z]?(?:\s?[-–]\s?\d{1,4})?)[\s,|·•]+(?:D[-–\s])?(\d{5})\s+([A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?)")
# Words that can stand right before the street in a legal notice but are not part of it.
BEFORE_STREET = re.compile(r"^.*\b(?:GmbH|mbH|KG|KGaA|AG|SE|OHG|GbR|e\.\s?V\.|Impressum|Adresse|Anschrift|Sitz|Hausanschrift|Postanschrift|TMG|DDG)(?![\w])[.:]?\s*")


def _text(html: str) -> tuple[str, BeautifulSoup]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "template"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ")).strip(), soup


def _robots(c: httpx.Client, base: str) -> RobotFileParser | None:
    try:
        page = fetch_page_text(c, urljoin(base, "/robots.txt"))
    except httpx.HTTPError:
        return None
    if page is None:
        return None
    rp = RobotFileParser()
    rp.parse(page.splitlines())
    return rp


def fetch_page_text(c: httpx.Client, url: str) -> str | None:
    from .net import is_public
    if not is_public(url):
        return None
    resp = c.get(url, follow_redirects=False)
    return resp.text[:200_000] if resp.status_code == 200 else None


def _crawl(url: str) -> dict:
    """Home page plus at most one legal, careers and about page."""
    pages: dict[str, dict] = {}
    started = time.time()
    with client(5) as c:
        rp = _robots(c, url)

        def allowed(u):
            return rp is None or rp.can_fetch(USER_AGENT, u)
        if not allowed(url):
            return {"pages": {}, "about": "", "error": "robots.txt does not allow reading this site"}
        try:
            got = fetch_page(c, url)
        except httpx.HTTPError as e:
            return {"pages": {}, "about": "", "error": type(e).__name__}
        if not got:
            return {"pages": {}, "about": "", "error": "page not available"}
        home_url, html = got
        text, soup = _text(html)
        pages["home"] = {"url": home_url, "text": text[:20_000]}
        meta = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
        about = re.sub(r"\s+", " ", (meta.get("content") or "") if meta else "").strip()[:300]
        host = (urlsplit(home_url).hostname or "").removeprefix("www.")
        links: dict[str, str] = {}
        contact = {"linkedin": "", "mailto": [], "tel": []}
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.lower().startswith(("mailto:", "tel:")):
                kind, value = href.split(":", 1)
                if len(contact[kind.lower()]) < 10:
                    contact[kind.lower()].append(unquote(value.split("?")[0])[:100])
                continue
            m = re.match(r"https?://(?:[a-z]+\.)?linkedin\.com/company/[^/?#\s]+", href)
            if m and not contact["linkedin"]:
                contact["linkedin"] = m[0]
            try:
                target = urljoin(home_url, a["href"]).split("#")[0]
                same_site = (urlsplit(target).hostname or "").endswith(host)
            except ValueError:
                continue
            if not target.startswith("http") or not same_site or target == home_url:
                continue
            hay = f"{a.get_text(' ')} {urlsplit(target).path}".lower()
            for kind, words in PAGES.items():
                if kind not in links and re.search(words, hay):
                    links[kind] = target
        for kind, target in links.items():
            if not allowed(target) or time.time() - started > SITE_SECONDS:
                continue
            try:
                got = fetch_page(c, target)
            except httpx.HTTPError:
                continue
            if got:
                pages[kind] = {"url": got[0], "text": _text(got[1])[0][:20_000]}
    return {"pages": pages, "about": about, "error": "", "contact": contact}


def _snippet(text: str, m: re.Match) -> str:
    a, b = max(0, m.start() - 60), min(len(text), m.end() + 60)
    return ("…" if a else "") + text[a:b].strip() + ("…" if b < len(text) else "")


def extract(site: dict) -> dict:
    pages = site["pages"]
    facts = {"employees": None, "canteen": None, "decision_maker": None, "signals": [], "addresses": [],
             "read": bool(site["pages"]), "about": site["about"], "error": site["error"]}
    counts = []
    for kind in ("about", "home", "careers", *(k for k in pages if k.startswith("job"))):
        page = pages.get(kind)
        if not page:
            continue
        for m in HEADCOUNT.finditer(page["text"]):
            raw = m[1]
            n = int(re.sub(r"\D", "", raw))
            if 10 <= n <= 500_000 and not (1900 <= n <= 2100 and raw.isdigit()):  # "2024 Mitarbeiter" is a year
                counts.append((n, page["url"], _snippet(page["text"], m)))
        for found, rx in (("yes", CANTEEN_YES), ("no", CANTEEN_NO)):
            m = rx.search(page["text"])
            if m and (facts["canteen"] is None or found == "yes"):
                facts["canteen"] = {"value": found, "evidence": _snippet(page["text"], m), "url": page["url"]}
        for kind_, (label, rx) in SIGNALS.items():
            m = re.search(rx, page["text"], re.I)
            if m and all(s["type"] != kind_ for s in facts["signals"]):
                facts["signals"].append({"type": kind_, "label": label, "evidence": _snippet(page["text"], m), "url": page["url"]})
    if counts:
        # The number mentioned most often; the larger one if there is a tie.
        votes = Counter(c[0] for c in counts)
        n, url, ev = max(counts, key=lambda c: (votes[c[0]], c[0]))
        facts["employees"] = {"value": n, "url": url, "evidence": ev}
    legal = pages.get("legal")
    if legal:
        for m in LEADER.finditer(legal["text"]):
            if not NOT_NAMES.search(m[2]):
                facts["decision_maker"] = {"name": m[2].strip(), "role": m[1], "url": legal["url"]}
                break
        for m in ADDRESS.finditer(legal["text"]):
            street = BEFORE_STREET.sub("", m[1]).strip()
            if not re.search(r"[A-Za-zäöüß]{3}", street):
                continue
            a = f"{street}, {m[2]} {m[3]}"
            if a not in facts["addresses"]:
                facts["addresses"].append(a)
        facts["addresses"] = facts["addresses"][:3]
    return facts


GENERAL = ("info", "kontakt", "contact", "office", "mail", "zentrale", "hallo", "hello", "team", "post", "empfang", "verwaltung", "hr", "personal", "service")
PHONE = re.compile(r"(?:Tel(?:efon)?|Fon|Phone)\b\.?\s*:?\s*((?:\+49|0)[\d\s()/\-–.]{6,20}\d)", re.I)


def contact_data(url: str) -> dict:
    """General email address, phone number and LinkedIn page. Personal email addresses are left out on purpose."""
    empty = {"email": "", "phone": "", "linkedin": ""}
    if not url:
        return empty
    try:
        site = cached_json("website", (url,), lambda: _crawl(url))
        if "contact" not in site and site["pages"]:  # saved before contact data was collected
            site = _crawl(url)
            put(key("website", url), json.dumps(site, ensure_ascii=False), "website")
    except Exception:
        return empty
    texts = " ".join(site["pages"][k]["text"] for k in ("legal", "home") if k in site["pages"])
    found = site.get("contact") or {"linkedin": "", "mailto": [], "tel": []}
    mails = found["mailto"] + re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.sub(r"\s*[\[(](?:at|ät)[\])]\s*", "@", texts))
    general = [m.lower().rstrip(".") for m in mails if m.split("@")[0].lower() in GENERAL]
    general.sort(key=lambda m: GENERAL.index(m.split("@")[0]))
    phone = PHONE.search(texts)
    return {"email": general[0] if general else "", "phone": (phone[1].strip() if phone else found["tel"][0] if found["tel"] else ""), "linkedin": found["linkedin"]}


def pages_of(url: str) -> dict:
    """The page texts as they were read, from the cache."""
    try:
        return cached_json("website", (url,), lambda: _crawl(url))["pages"]
    except Exception:
        return {}


def read_website(url: str, job_pages: dict | None = None) -> dict:
    """Facts from the website, plus the texts of the company's own job ads."""
    if not url:
        site = {"pages": {}, "about": "", "error": "no website known"}
    else:
        try:
            site = cached_json("website", (url,), lambda: _crawl(url))
        except Exception as e:  # one broken site must never stop the run
            site = {"pages": {}, "about": "", "error": type(e).__name__}
    facts = extract({**site, "pages": {**site["pages"], **(job_pages or {})}})
    facts["read"] = bool(site["pages"])
    return facts
