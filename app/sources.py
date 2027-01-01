"""Company discovery: OpenStreetMap (Nominatim + Overpass) and Wikidata."""
import math
import re
import threading
import time
from urllib.parse import urlsplit

import httpx

from .cache import cached_json
from .config import cfg
from .net import client

_nominatim_lock = threading.Lock()
_last_call = 0.0
NOMINATIM_GAP = 1.1  # seconds between two lookups (usage policy: at most one per second)
# Wikidata classes for businesses: company, enterprise, bank, insurer, publisher, software firm, ...
COMPANY_TYPES = ("Q4830453 Q783794 Q6881511 Q891723 Q167037 Q1058914 Q18388277 Q22687 Q2085381 Q210167 Q658255 Q161726 "
                 "Q2143354 Q786820 Q13235160 Q507619 Q1589009 Q740752 Q46970 Q1480166 Q219577 Q249556 "
                 "Q3277997 Q1227557 Q13601825 Q2169973 Q460178 Q6500733").split()
PLACE_TYPES = {"city", "town", "village", "municipality", "borough", "suburb", "county", "state"}


def _nominatim(params: dict) -> list[dict]:
    def load():
        global _last_call
        with _nominatim_lock:  # usage policy: at most one request per second
            time.sleep(max(0.0, _last_call + NOMINATIM_GAP - time.time()))
            try:
                with client() as c:
                    resp = c.get(cfg()["sources"]["nominatim"], params=params)
                    resp.raise_for_status()
                    return resp.json()
            finally:
                _last_call = time.time()
    params = {"format": "jsonv2", "addressdetails": 1, "countrycodes": cfg()["country_codes"], **params}
    return cached_json("geocode", (params,), load)


def find_places(city: str) -> list[dict]:
    """Possible cities for a typed name, best first."""
    out, seen = [], set()
    for h in _nominatim({"q": city, "limit": 8}):
        if h.get("addresstype") not in PLACE_TYPES:
            continue
        state = h.get("address", {}).get("state", "")
        name = h.get("name") or h["display_name"].split(",")[0]
        if (name, state) in seen:
            continue
        seen.add((name, state))
        out.append({"name": name, "label": h["display_name"], "state": state,
                    "lat": float(h["lat"]), "lon": float(h["lon"]),
                    "osm": f"{h.get('osm_type')}/{h.get('osm_id')}", "importance": h.get("importance", 0)})
    return out


def distance_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 12742 * math.asin(math.sqrt(a))


def locate(query: str, place: dict, radius_km: float) -> dict | None:
    """Find a company or address near the city. Results outside the radius are rejected."""
    d = radius_km / 111
    dx = d / max(0.2, math.cos(math.radians(place["lat"])))
    box = f"{place['lon'] - dx:.4f},{place['lat'] + d:.4f},{place['lon'] + dx:.4f},{place['lat'] - d:.4f}"
    try:
        hits = _nominatim({"q": query, "limit": 1, "viewbox": box, "bounded": 1})
    except httpx.HTTPError:
        return None
    if not hits:
        return None
    h = hits[0]
    lat, lon = float(h["lat"]), float(h["lon"])
    if distance_km(lat, lon, place["lat"], place["lon"]) > radius_km:
        return None
    a = h.get("address", {})
    street = " ".join(x for x in (a.get("road"), a.get("house_number")) if x)
    town = " ".join(x for x in (a.get("postcode"), a.get("city") or a.get("town") or a.get("village")) if x)
    return {"lat": lat, "lon": lon, "address": ", ".join(x for x in (street, town) if x),
            "kind": f"{h.get('category', '')}/{h.get('type', '')}", "has_street": bool(street)}


def domain_of(url: str | None) -> str:
    if not url:
        return ""
    host = (urlsplit(url if "//" in url else "//" + url).hostname or "").lower()
    return host.removeprefix("www.")


def clean_url(url: str | None) -> str:
    url = (url or "").split(";")[0].strip()
    if url and "//" not in url:
        url = "https://" + url
    return url if url.startswith(("http://", "https://")) else ""


def osm_companies(place: dict, radius_km: float) -> list[dict]:
    a = f"(around:{int(radius_km * 1000)},{place['lat']:.5f},{place['lon']:.5f})"
    query = f"""[out:json][timeout:90];
(nwr[office][name][~"^(contact:)?website$"~"."]{a};
 nwr[office][name][wikidata]{a};
 nwr[man_made=works][name]{a};
 nwr[landuse~"^(industrial|commercial)$"][name][wikidata]{a};);
out center tags;"""

    def load():
        errors = []
        for url in cfg()["sources"]["overpass"]:
            try:
                with client(100) as c:
                    resp = c.post(url, data={"data": query})
                    resp.raise_for_status()
                    data = resp.json()
                if data.get("elements"):
                    return data["elements"]
                errors.append(f"{url}: {data.get('remark', 'no results')}")
            except (httpx.HTTPError, ValueError) as e:
                errors.append(f"{url}: {e}")
        raise RuntimeError("OpenStreetMap company search failed. " + " | ".join(errors))

    out = []
    for e in cached_json("overpass", (query,), load):
        t = e.get("tags", {})
        pos = e if "lat" in e else e.get("center")
        if not pos:
            continue
        website = clean_url(t.get("website") or t.get("contact:website"))
        street = " ".join(x for x in (t.get("addr:street"), t.get("addr:housenumber")) if x)
        town = " ".join(x for x in (t.get("addr:postcode"), t.get("addr:city")) if x)
        out.append({
            "name": re.split(r"\s+\|\s+", t["name"])[0].strip(), "website": website, "domain": domain_of(website),
            "lat": pos["lat"], "lon": pos["lon"], "address": ", ".join(x for x in (street, town) if x),
            "office": t.get("office", ""), "kind": t.get("office") or t.get("man_made") or "industrial site",
            "wikidata": t.get("wikidata", ""), "sources": [f"https://www.openstreetmap.org/{e['type']}/{e['id']}"],
        })
    return out


def wikidata_companies(place: dict, radius_km: float) -> list[dict]:
    # Step 1: only the ids. The inner query keeps populated places in the radius, then looks up
    # which companies have their head office there. One query for everything times out in big cities.
    ids_query = f"""SELECT DISTINCT ?c ?links WHERE {{
  hint:Query hint:optimizer "None".
  {{ SELECT DISTINCT ?p WHERE {{
    SERVICE wikibase:around {{ ?p wdt:P625 ?loc.
      bd:serviceParam wikibase:center "Point({place['lon']:.4f} {place['lat']:.4f})"^^geo:wktLiteral;
        wikibase:radius "{radius_km:g}". }}
    ?p wdt:P1082 []. }} }}
  ?c wdt:P159 ?p; wdt:P31 ?t; wikibase:sitelinks ?links.
  VALUES ?t {{ {" ".join("wd:" + t for t in COMPANY_TYPES)} }}
  FILTER NOT EXISTS {{ ?c wdt:P576 [] }}
}} ORDER BY DESC(?links) LIMIT 400"""

    def ask(c, query):
        resp = c.get(cfg()["sources"]["wikidata"], params={"query": query, "format": "json"})
        resp.raise_for_status()
        return [{k: v["value"] for k, v in b.items()} for b in resp.json()["results"]["bindings"]]

    def load():
        with client(40) as c:
            links = {b["c"].rsplit("/", 1)[-1]: b["links"] for b in ask(c, ids_query)}
            ids, rows = list(links), []
            for i in range(0, len(ids), 200):  # Step 2: details
                rows += ask(c, f"""SELECT ?c ?cLabel ?emp ?site ?coord ?own ?indLabel WHERE {{
  VALUES ?c {{ {" ".join("wd:" + q for q in ids[i:i + 200])} }}
  OPTIONAL {{ ?c wdt:P1128 ?emp }} OPTIONAL {{ ?c wdt:P856 ?site }}
  OPTIONAL {{ ?c p:P159/pq:P625 ?coord }} OPTIONAL {{ ?c wdt:P625 ?own }}
  OPTIONAL {{ ?c wdt:P452 ?ind }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "de,en". }}
}}""")
        for r in rows:
            r["links"] = links.get(r["c"].rsplit("/", 1)[-1], "0")
        return rows

    by_id: dict[str, dict] = {}
    for b in cached_json("wikidata", (ids_query,), load):
        qid = b["c"].rsplit("/", 1)[-1]
        label = b.get("cLabel", qid)
        if re.fullmatch(r"Q\d+", label):
            continue  # no readable name
        website = clean_url(b.get("site"))
        co = by_id.setdefault(qid, {
            "name": re.sub(r"\s*\((Unternehmen|.*hersteller|Germany)\)$", "", label),
            "website": website, "domain": domain_of(website), "lat": None, "lon": None, "address": "",
            "office": "", "kind": b.get("indLabel", ""), "wikidata": qid, "employees": None,
            "sitelinks": int(b.get("links", 0)), "sources": [f"https://www.wikidata.org/wiki/{qid}"]})
        if b.get("emp"):
            co["employees"] = max(co["employees"] or 0, int(float(b["emp"])))
        for field in ("coord", "own"):
            m = re.match(r"Point\(([-\d.]+) ([-\d.]+)\)", b.get(field, ""))
            # Some entries carry a wrong position, so only accept one inside the search radius.
            if m and co["lat"] is None and distance_km(
                    float(m[2]), float(m[1]), place["lat"], place["lon"]) <= radius_km:
                co["lon"], co["lat"] = float(m[1]), float(m[2])
    return list(by_id.values())
