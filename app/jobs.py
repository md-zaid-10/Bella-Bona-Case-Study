"""Job ads from the Bundesagentur für Arbeit: who is hiring office staff near the city right now.
The ads give real workplace addresses, and their texts often mention benefits, canteen and headcount."""
import base64
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from bs4 import BeautifulSoup

from .cache import cached_json
from .config import cfg
from .net import client
from .scoring import core_name, fold
from .sources import distance_km

HEADERS = {"X-API-Key": "jobboerse-jobsuche"}  # the public key of the agency's own job search page
NOT_COMPANY_SITES = ("arbeitsagentur.", "linkedin.", "xing.", "stepstone.", "indeed.", "kununu.", "facebook.", "instagram.",
                     "youtube.", "google.", "gmail.", "gmx.", "web.de", "t-online.", "outlook.", "hotmail.", "whatsapp.")


def _search(query: str, place: dict, radius: float) -> list[dict]:
    params = {"was": query, "wo": place["name"], "umkreis": next((r for r in (15, 25, 50) if r >= radius), 50),
              "size": 200, "page": 1, "angebotsart": 1, "zeitarbeit": "false", "pav": "false"}

    def load():
        with client(15) as c:
            resp = c.get(cfg()["sources"]["jobs"] + "/v6/jobs", params=params, headers=HEADERS)
            resp.raise_for_status()
            rows = []
            for j in resp.json().get("ergebnisliste") or []:
                spot = (j.get("stellenlokationen") or [{}])[0]
                a = spot.get("adresse") or {}
                street = " ".join(x for x in (a.get("strasse"), a.get("hausnummer")) if x)
                town = " ".join(x for x in (a.get("plz"), (a.get("ort") or "").split(",")[0]) if x)
                rows.append({"firm": (j.get("firma") or "").strip(), "title": j.get("stellenangebotsTitel") or "",
                             "ref": j.get("referenznummer") or "", "date": j.get("datumErsteVeroeffentlichung") or "",
                             "lat": spot.get("breite"), "lon": spot.get("laenge"), "street": street, "town": town})
            return rows
    # The day is part of the key: job ads change daily.
    return cached_json("jobs", (params, date.today().isoformat()), load)


def job_companies(place: dict, radius: float) -> list[dict]:
    conf = cfg()["jobs"]
    signal_title = re.compile(conf["signal_title"], re.I)
    queries = conf["signal_queries"] + conf["discovery_queries"]
    with ThreadPoolExecutor(4) as ex:
        results = list(ex.map(lambda q: _search(q, place, radius), queries))
    oldest = (date.today() - timedelta(days=conf["max_age_days"])).isoformat()
    firms: dict[str, dict] = {}
    for row in {r["ref"]: r for rows in results for r in rows}.values():
        if not row["firm"] or not row["ref"] or not row["lat"] or (row["date"] and row["date"] < oldest):
            continue
        if distance_km(row["lat"], row["lon"], place["lat"], place["lon"]) > radius:
            continue
        f = firms.setdefault(core_name(row["firm"], place["name"]) or row["firm"].lower(), {"names": Counter(), "jobs": []})
        f["names"][re.sub(r"\s+", " ", row["firm"])] += 1
        f["jobs"].append(row)
    out = []
    for f in firms.values():
        ads = sorted(f["jobs"], key=lambda j: (not signal_title.search(j["title"]), not j["street"], j["ref"]))
        exact = Counter((j["street"], j["town"], j["lat"], j["lon"]) for j in ads if j["street"])
        co = {"name": f["names"].most_common(1)[0][0], "website": "", "domain": "", "lat": None, "lon": None, "address": "",
              "office": "", "kind": "", "wikidata": "", "sources": [job_url(ads[0]["ref"])],
              "open_jobs": len(ads), "job_ads": [{k: j[k] for k in ("title", "ref", "date")} for j in ads[:3]],
              "job_signal": next(({k: j[k] for k in ("title", "ref", "date")} for j in ads if signal_title.search(j["title"])), None),
              "area": {"lat": ads[0]["lat"], "lon": ads[0]["lon"], "town": ads[0]["town"]}}
        if exact:
            (street, town, lat, lon), _ = exact.most_common(1)[0]
            co.update(lat=lat, lon=lon, address=f"{street}, {town}")
        out.append(co)
    return out


def job_url(ref: str) -> str:
    return "https://www.arbeitsagentur.de/jobsuche/jobdetail/" + ref


def job_text(ref: str) -> str:
    def load():
        with client(8) as c:
            code = base64.b64encode(ref.encode()).decode()
            resp = c.get(f"{cfg()['sources']['jobs']}/v4/jobdetails/{code}", headers=HEADERS)
            resp.raise_for_status()
            return resp.json().get("stellenangebotsBeschreibung") or ""
    text = cached_json("website", ("job", ref), load)
    return re.sub(r"\s+", " ", BeautifulSoup(text, "html.parser").get_text(" ")).strip()[:12_000]


def website_from_text(name: str, text: str) -> str:
    """The company's own address in its job ad. Accepted only if it contains part of the company name."""
    words = [w for w in re.findall(r"[a-z0-9]{4,}", fold(name)) if w not in ("gmbh", "group", "gruppe", "holding", "deutschland", "service", "services", "germany")]
    initials = "".join(w[0] for w in re.findall(r"[a-z0-9]+", fold(name)) if w not in ("gmbh", "co", "kg", "ag", "und", "se"))
    for m in re.finditer(r"(?:https?://|www\.|@)([\w.-]+\.[a-z]{2,6})\b", text, re.I):
        host = m[1].lower().removeprefix("www.")
        if any(bad in host for bad in NOT_COMPANY_SITES):
            continue
        site = host.split(".")[-2] if host.count(".") else host
        flat = re.sub(r"[^a-z0-9]", "", fold(site))
        if any(w in flat for w in words) or (len(initials) >= 3 and flat == initials):
            return "https://www." + ".".join(host.split(".")[-2:])
    return ""
