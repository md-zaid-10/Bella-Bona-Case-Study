"""Merging, filtering and scoring. Plain Python, so every point can be explained."""
import re

from .config import cfg

SOURCE_NAMES = {"openstreetmap.org": "OpenStreetMap", "wikidata.org": "Wikidata", "arbeitsagentur.de": "Job ads"}
LEGAL_WORDS = re.compile(r"\b(gmbh|mbh|co|kg|kgaa|ag|se|ohg|eg|ug|gbr|e\.? ?v|haftungsbeschraenkt|gesellschaft|deutschland|germany|und|u)\b")


def fold(text: str) -> str:
    text = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return text


def core_name(name: str, city: str = "") -> str:
    """'Baumüller Nürnberg GmbH' -> 'baumueller', so the same company matches across sources."""
    plain = re.sub(r"[^a-z0-9. ]", " ", fold(name))
    core = re.sub(r"[^a-z0-9]", "", LEGAL_WORDS.sub(" ", plain))
    short = core.replace(re.sub(r"[^a-z]", "", fold(city)), "") if city else core
    return short if len(short) >= 3 else core


def _matches(words: list[str], text: str) -> bool:
    return any(re.search(r"\b" + re.escape(w) + (r"\b" if len(w) <= 4 else ""), text) for w in words)


def industry_of(co: dict, conf: dict) -> tuple[str, bool]:
    for text in (f"{co.get('kind', '')}".lower(), co["name"].lower()):
        for label, words in conf["target_industries"].items():
            if text and _matches(words, text):
                return label, True
    if co.get("kind") in ("industrial", "commercial", "industrial site"):
        return "Industrial", True
    return "Other", False


UNCLEAR = ("", None, "company", "yes")  # the databases do not say what the company does


def refine_industry(co: dict, conf: dict) -> None:
    """Use the website's own summary when the databases give no industry."""
    if not co["target_industry"] and co.get("kind") in UNCLEAR and co.get("about"):
        co["industry"], co["target_industry"] = industry_of({"kind": co["about"], "name": co["name"]}, conf)


def excluded(co: dict, conf: dict) -> bool:
    d = co["domain"]
    return bool(re.search(conf["exclude_name"], co["name"], re.I)
                or (not co["wikidata"] and re.search(conf["exclude_small"], co["name"], re.I))
                or any(d == x or d.endswith("." + x) for x in conf["exclude_domains"])
                or any(o.strip() in conf["exclude_office"] for o in co["office"].split(";"))
                or (not co["website"] and not co["wikidata"] and not co.get("open_jobs")))


def merge(osm: list[dict], wiki: list[dict], jobs: list[dict], conf: dict, place: dict) -> list[dict]:
    """One entry per company. OpenStreetMap gives the location, Wikidata the size, job ads the current activity."""
    from .sources import distance_km
    out: list[dict] = []
    index: dict[str, dict] = {}

    def keys(co):
        if co["wikidata"]:
            yield "q:" + co["wikidata"]
        if co["domain"]:
            yield "d:" + co["domain"]
        core = core_name(co["name"], place["name"])
        if len(core) >= 3:
            yield "n:" + core

    def same_place_first_word(co):
        """'SUSE Software Solutions Germany GmbH' is 'SUSE' if both are at the same place."""
        first = re.split(r"[^a-z0-9]+", fold(co["name"]))[0]
        old = index.get("n:" + first) if len(first) >= 4 else None
        if old and co["lat"] is not None and old["lat"] is not None \
                and distance_km(co["lat"], co["lon"], old["lat"], old["lon"]) < 1.5:
            return old

    for co in wiki + osm + jobs:
        if excluded(co, conf):
            continue
        co = {"employees": None, "sitelinks": 0, "open_jobs": 0, "job_ads": [], "job_signal": None, "area": None, "legal_name": "", **co}
        is_job, is_osm = bool(co["open_jobs"]), "openstreetmap" in co["sources"][0]
        if is_job:
            co["legal_name"] = co["name"]
        old = next((index[k] for k in keys(co) if k in index), None) or (same_place_first_word(co) if is_job else None)
        if old is None:
            co["location_type"] = "" if co["lat"] is None else "workplace in job ad" if is_job else "mapped"
            co["osm_loc"] = is_osm
            out.append(co)
            old = co
        else:
            if co["sources"][0] not in old["sources"] and len(old["sources"]) < 5:
                old["sources"].extend(co["sources"])
            if co["lat"] is not None and (old["lat"] is None or (is_osm and not old["osm_loc"])):
                old.update(lat=co["lat"], lon=co["lon"], location_type="workplace in job ad" if is_job else "mapped", osm_loc=is_osm)
                old["address"] = co["address"] or old["address"]
            elif is_job and co["address"] and not old["address"] and distance_km(co["lat"], co["lon"], old["lat"], old["lon"]) < 0.3:
                old["address"] = co["address"]
            for f in ("website", "domain", "wikidata", "kind", "employees", "open_jobs", "job_ads", "job_signal", "area", "legal_name"):
                old[f] = old.get(f) or co.get(f)
            old["sitelinks"] = max(old["sitelinks"], co["sitelinks"])
        for k in keys(co):
            index.setdefault(k, old)
    for co in out:
        co["industry"], co["target_industry"] = industry_of(co, conf)
        co["employees_source"] = "Wikidata" if co["employees"] else ""
        co["source_names"] = [n for part, n in SOURCE_NAMES.items() if any(part in u for u in co["sources"])]
    return [c for c in out if not (c["employees"] and c["employees"] < conf["min_employees"])]


def size_points(co: dict, top: int) -> tuple[float, str]:
    n = co.get("employees")
    if n:
        share = 1.0 if n >= 250 else 0.8 if n >= 100 else 0.6
        return top * share, f"{n:,} employees (company-wide, {co['employees_source']})"
    if co.get("open_jobs", 0) >= 10:
        return top * 0.5, f"Headcount unknown; {co['open_jobs']} current office jobs nearby suggest a larger employer"
    if co.get("sitelinks"):
        return top * 0.45, "Headcount unknown; has a Wikipedia/Wikidata entry, so probably larger"
    if co.get("kind") in ("works", "industrial", "industrial site", "commercial"):
        return top * 0.35, "Headcount unknown; production or industrial site"
    if re.search(r"\b(AG|SE|Holding|Gruppe|Group|Werke?)\b", co["name"]):
        return top * 0.35, "Headcount unknown; company form suggests a larger firm"
    return top * 0.15, "Headcount unknown"


def first_score(co: dict, conf: dict) -> float:
    """Cheap score from public databases only, used to decide who gets researched."""
    s = conf["scoring"]
    unclear = not co["target_industry"] and co.get("kind") in UNCLEAR  # decided later from the website
    pts = size_points(co, s["size"])[0] + s["industry"] * (1 if co["target_industry"] else 0.5 if unclear else 0.25)
    pts += min(co["sitelinks"], 10) + (5 if co["website"] else 0) + (3 if co["lat"] is not None else 0)
    pts += min(co.get("open_jobs", 0), 8) + (8 if co.get("job_signal") else 0) + 4 * (len(co.get("source_names", [])) - 1)
    return round(pts, 1)


def canteen_of(co: dict, conf: dict) -> dict:
    found = co.get("canteen_found")
    if found and found["value"] == "yes":
        return {"value": "Yes", "status": "found", "share": 0, **{k: found[k] for k in ("evidence", "url")}}
    if found:
        return {"value": "Probably not", "status": "estimated", "share": 0.8, **{k: found[k] for k in ("evidence", "url")}}
    if (co.get("employees") or 0) >= conf["likely_canteen_from"]:
        return {"value": "Likely", "status": "estimated", "share": 0.2,
                "evidence": f"Not stated; typical for {conf['likely_canteen_from']:,}+ employees", "url": ""}
    return {"value": "Unknown", "status": "unknown", "share": 0.5, "evidence": "Not mentioned on the pages read", "url": ""}


def add_job_signals(co: dict, conf: dict) -> None:
    """Current job ads are the strongest evidence, so they come first and replace the website keyword."""
    from .jobs import job_url
    signals = [s for s in co.get("signals", []) if s["type"] not in ("job_ad_office_hr", "many_open_jobs")]
    first = []
    if co.get("job_signal"):
        ad = co["job_signal"]
        first.append({"type": "job_ad_office_hr", "label": "Current job ad for an office or HR role",
                      "evidence": f"{ad['title']} (published {ad['date']})", "url": job_url(ad["ref"])})
        signals = [s for s in signals if s["type"] != "hiring_office_hr"]
    if co.get("open_jobs", 0) >= conf["jobs"]["many_open_jobs"]:
        first.append({"type": "many_open_jobs", "label": f"{co['open_jobs']} current office jobs nearby",
                      "evidence": "; ".join(a["title"] for a in co["job_ads"]), "url": job_url(co["job_ads"][0]["ref"])})
    co["signals"] = first + signals


def reliability_of(co: dict) -> tuple[float, str, str]:
    """Share of the points, level, and reason. Counts independent sources that confirm the company."""
    names = [n for n in co.get("source_names", [])]
    if co.get("website_read"):
        names.append("Company website")
    if co.get("register") and co["register"]["status"] == "ACTIVE":
        names.append("LEI register")
    co["confirmed_by"] = names
    n = len(names)
    exact = co.get("location_type") != "approximate area"
    level = "high" if n >= 3 and exact else "medium" if n >= 2 else "low"
    why = f"Confirmed by {n} source{'s' if n != 1 else ''}: {', '.join(names)}"
    if not exact:
        why += ". The exact address is unknown"
    if co.get("headcount_conflict"):
        why += ". " + co["headcount_conflict"]
        level = "medium" if level == "high" else level
    return {"high": 1.0, "medium": 0.5, "low": 0.0}[level], level, why


def full_score(co: dict, conf: dict) -> None:
    s = conf["scoring"]
    size, why = size_points(co, s["size"])
    add_job_signals(co, conf)
    signals = co["signals"]
    share, co["reliability"], reliable_why = reliability_of(co)
    co["canteen"] = canteen_of(co, conf)
    co["breakdown"] = [
        {"factor": "Company size", "points": round(size, 1), "max": s["size"], "why": why},
        {"factor": "Buying signals", "points": min(s["signals"], sum(conf["signal_points"].get(x["type"], 5) for x in signals)), "max": s["signals"],
         "why": ", ".join(x["label"] for x in signals) or "None found on the pages read"},
        {"factor": "Industry fit", "points": s["industry"] if co["target_industry"] else s["industry"] / 4,
         "max": s["industry"], "why": co["industry"] if co["target_industry"] else "Outside the target industries"},
        {"factor": "Canteen", "points": round(co["canteen"]["share"] * s["canteen"], 1), "max": s["canteen"],
         "why": f"{co['canteen']['value']}: {co['canteen']['evidence']}"},
        {"factor": "Data reliability", "points": round(share * s["reliability"], 1), "max": s["reliability"], "why": reliable_why},
    ]
    co["rule_score"] = round(sum(b["points"] for b in co["breakdown"]), 1)


def tier(score: float) -> str:
    return "high" if score >= 70 else "medium" if score >= 45 else "low"


def plain_description(co: dict, city: str) -> str:
    kind = {"Other": "Company", "Finance": "Finance company", "Tech": "Tech company", "Media": "Media company",
            "Pharma": "Pharma company", "Industrial": "Industrial company"}.get(co["industry"], "Professional services firm")
    parts = [f"{kind} in the {city} area"
             + (f" with about {co['employees']:,} employees company-wide." if co.get("employees") else "; headcount not public.")]
    if co.get("signals"):
        parts.append("Signals: " + ", ".join(x["label"][0].lower() + x["label"][1:] for x in co["signals"][:2]) + ".")
    parts.append({"Yes": "It already has a canteen.", "Probably not": "It offers meal subsidies, so it probably has no canteen.",
                  "Likely": "A company this large often has its own canteen.",
                  "Unknown": "No canteen information found."}[co["canteen"]["value"]])
    return " ".join(parts)
