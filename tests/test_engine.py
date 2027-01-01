"""Run:  .venv/bin/pip install pytest && .venv/bin/python -m pytest -q
Needs Postgres and Redis. Uses its own database `leads_test` and Redis db 9."""
import os
import time

import httpx
import psycopg
import pytest

ADMIN = os.getenv("TEST_ADMIN_URL", "postgresql://lead:lead@localhost:5433/leads")
with psycopg.connect(ADMIN, autocommit=True) as c:
    c.execute("DROP DATABASE IF EXISTS leads_test WITH (FORCE)")
    c.execute("CREATE DATABASE leads_test")
os.environ["DATABASE_URL"] = ADMIN.rsplit("/", 1)[0] + "/leads_test"
os.environ["REDIS_URL"] = os.getenv("TEST_REDIS_URL", "redis://localhost:6380/9")
os.environ["GROQ_API_KEY"] = os.environ["GEMINI_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app import cache, graph, jobs, recheck, llm, main, net, register, scoring, sources, store, website  # noqa: E402
from tests import fake_world as world  # noqa: E402

net.TRANSPORT = httpx.MockTransport(world.handler)


@pytest.fixture(scope="session")
def api():
    with TestClient(main.app) as c:
        yield c


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    cache.r.flushdb()
    world.calls.clear(); world.fail.clear(); world.limited.clear(); world.llm_prompts.clear(); llm._blocked.clear(); llm._slow.clear(); register._times.clear()
    monkeypatch.setattr(sources, "NOMINATIM_GAP", 0)
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(k, "")


def search(api, refresh=True):
    place = api.get("/api/places", params={"q": "Nürnberg"}).json()["places"][0]
    sid = api.post("/api/searches", json={"place": place, "refresh": refresh}).json()["id"]
    return sid, wait(api, sid)


def wait(api, sid):
    import threading
    for _ in range(600):
        s = api.get(f"/api/searches/{sid}").json()
        if s["status"] != "running":
            return s
        threading.Event().wait(0.05)
    raise AssertionError("timeout")


def test_top_50(api):
    _, s = search(api)
    assert s["status"] == "done", s["error"]
    cs = s["companies"]
    names = [c["name"] for c in cs]
    assert len(cs) == 50 and [c["rank"] for c in cs] == list(range(1, 51))
    assert sorted(c["first_rank"] for c in cs) == list(range(1, 51))
    assert [c["score"] for c in cs] == sorted((c["score"] for c in cs), reverse=True)
    assert all(c["description"] and sources.distance_km(c["lat"], c["lon"], 49.4539, 11.0773) <= 15 for c in cs)
    assert not any(x in " ".join(names) for x in ("Lehrstuhl", "Allianz", "DEVK", "Hochschule", "Wiki", "Winzig", "Ortlos", "Q1122087", "Randstad", "Zuweit", "Zualt"))
    with_site = [c["domain"] for c in cs if c["domain"]]
    assert len(set(with_site)) == len(with_site), "each company once"
    for c in cs:
        assert abs(sum(b["points"] for b in c["breakdown"]) - c["rule_score"]) < 0.2


def test_merge_uses_best_source(api):
    _, s = search(api)
    by = {c["name"]: c for c in s["companies"]}
    suse = next(c for n, c in by.items() if "SUSE" in n)
    assert suse["employees_source"] in ("Wikidata", "company website") and (suse["lat"], suse["lon"]) == (49.4288, 11.0872)
    diehl = by.get("Diehl")
    assert diehl is None or diehl["location_type"] == "registered address"  # not Toulouse


def test_job_ads_and_register(api):
    _, s = search(api)
    by = {c["name"]: c for c in s["companies"]}
    datev = by["DATEV"]
    assert datev["location_type"] == "workplace in job ad" and datev["address"].startswith("Paumgartnerstr. 6")
    assert datev["signals"][0]["type"] == "job_ad_office_hr" and "arbeitsagentur.de" in datev["signals"][0]["url"]
    assert set(datev["confirmed_by"]) == {"Wikidata", "Job ads", "Company website", "LEI register"}
    assert datev["reliability"] == ("medium" if datev.get("headcount_conflict") else "high")
    assert not datev.get("headcount_conflict") or ("8,013" in datev["headcount_conflict"] and datev["employees"] == 8013), "a disagreement is shown, not hidden"
    bau = next(c for n, c in by.items() if "Baumüller" in n)
    assert bau["open_jobs"] == 5 and any(x["type"] == "many_open_jobs" for x in bau["signals"])
    neu = by["Neufirma Consulting GmbH"]
    assert neu["website"] == "https://www.neufirma-test.de" and neu["employees"] and neu["canteen"]["value"] in ("Probably not", "Yes")
    assert by["Ohnestrasse Software GmbH"]["location_type"] == "approximate area" and by["Ohnestrasse Software GmbH"]["reliability"] == "low"
    assert "Trolli" not in by, "closed according to the register"
    zinner = by.get("Zinner GmbH")
    assert zinner is None or zinner["register"] is None, "a different company with a similar name is no confirmation"


@pytest.mark.parametrize("a,b,same", [
    ("Baumüller Nürnberg GmbH", "Baumüller", True), ("DATEV eG", "Datev", True), ("Müller Medien GmbH &Co.KG", "Müller Medien GmbH & Co. KG", True),
    ("Zinner GmbH", "Zinner Vermögensverwaltung GmbH", False), ("Norma", "Norma Group SE", False)])
def test_name_matching(a, b, same):
    assert (scoring.core_name(a, "Nürnberg") == scoring.core_name(b, "Nürnberg")) == same


def test_website_from_job_ad():
    f = jobs.website_from_text
    assert f("Müller Medien GmbH", "Mehr: www.mueller-medien.de oder www.linkedin.com/x") == "https://www.mueller-medien.de"
    assert f("Muster GmbH", "Kontakt: a.b@agentur-xyz.de, www.stepstone.de") == ""


def test_ai_may_not_invent_a_missing_canteen():
    co = {"canteen": {"value": "Unknown"}, "description": "rules"}
    llm._apply([co], {"companies": [{"id": 0, "fit": 80, "reason": "Large staff and no canteen indicated", "description": "Big firm without a canteen."}]})
    assert "no canteen" not in co["ai_reason"] and co["description"] == "rules" and co["ai_fit"] == 80


def test_postgres_and_redis_reuse(api):
    sid, _ = search(api)
    before = dict(world.calls)
    sid2, s2 = search(api, refresh=False)
    assert sid2 == sid and len(s2["companies"]) == 50
    assert world.calls == before, "saved search must not use the internet"
    sid3, _ = search(api, refresh=True)
    assert sid3 != sid and world.calls == before, "new search is served from the Redis cache"


def test_tile_cache(api):
    a, b = api.get("/tiles/11/1087/700.png"), api.get("/tiles/11/1087/700.png")
    assert (a.headers["x-cache"], b.headers["x-cache"]) == ("MISS", "HIT") and a.content == b.content
    assert world.calls["tiles"] == 1 and cache.r.ttl("tile:11/1087/700") > 86400 * 29
    assert api.get("/tiles/3/99/0.png").status_code == 404


def test_resume_from_checkpoint(api, monkeypatch):
    real, seen = graph.read_website, []

    def breaks_later(url, job_pages=None):
        seen.append(url)
        if len(seen) == 45:
            os_error[0] = True
        if os_error[0]:
            raise RuntimeError("simulated crash")
        return real(url, job_pages)
    os_error = [False]
    monkeypatch.setattr(graph, "read_website", breaks_later)
    sid, s = search(api)
    assert s["status"] == "failed" and "simulated crash" in s["error"]
    os_error[0], first = False, world.calls["overpass"]
    seen.clear()
    seen.extend([""] * 100)
    api.post(f"/api/searches/{sid}/resume")
    s = wait(api, sid)
    assert s["status"] == "done" and len(s["companies"]) == 50
    assert world.calls["overpass"] == first
    assert len(seen) - 100 < s["stats"]["candidates"] - 35, "first batch was not repeated"


def gemini_calls(s):
    return sum(v for k, v in s["stats"].items() if k.startswith("llm_gemini"))


def test_ai_ranks_and_reroutes(api, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x"); monkeypatch.setenv("GEMINI_API_KEY", "y")
    world.fail.add("groq")
    _, s = search(api)
    cs = s["companies"]
    assert s["status"] == "done" and s["stats"]["llm_rerouted"] >= 1 and gemini_calls(s) >= 6
    assert s["stats"]["ai_ranked"] == 50, "companies the AI forgot are asked again"
    assert all(0 <= c["ai_fit"] <= 100 and c["description_by"] == "AI" for c in cs)
    assert all(abs(c["score"] - (0.6 * c["ai_fit"] + 0.4 * c["rule_score"])) < 0.11 for c in cs)
    assert [c["score"] for c in cs] == sorted((c["score"] for c in cs), reverse=True)
    assert not any("Mustermann" in p for p in world.llm_prompts), "managing directors are not sent to the AI"


def test_a_rejected_ai_text_never_lifts_a_company():
    base = {"first_score": 50, "rule_score": 80, "checks": [], "canteen": {"value": "Unknown"}, "signals": [], "about": "", "employees": None, "description": "", "description_by": "rules"}
    good, low, high = ({**base, "checks": [], "name": n, "ai_fit": f, "ai_reason": r} for n, f, r in (("Good", 75, "Large office."), ("Low", 20, "Has its own canteen."), ("High", 95, "Has its own canteen.")))
    assert [recheck.check_ai(c, "plain") for c in (good, low, high)] == [True, False, False] and low["ai_fit"] is None
    conf = {"ai_weight": .6, "top_n": 3}
    assert [(c["name"], c["score"]) for c in graph._top([good, low, high], conf)] == [("High", 80), ("Good", 77.0), ("Low", 44.0)]


def test_a_slow_model_is_not_asked_twice(monkeypatch):
    for k in ("GROQ_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(k, "x")
    asked = []

    def call(p, *_):
        asked.append(p["name"])
        if p["name"] == "gemini-flash":
            raise httpx.ReadTimeout("slow")
        return {"steps": {"a": 1}}, 1
    monkeypatch.setattr(llm, "_call", call)
    monkeypatch.setattr(llm.cache, "get", lambda k: None)
    llm._blocked.clear(); llm._slow.clear()
    writers = ["gemini-flash", "gemini-lite"]
    for i in range(3):
        llm._blocked.clear()  # the short pause is over, the model is still slow
        assert llm.ask_json(f"slow test {i}", {}, 0, time.time() + 60, need="steps", prefer=writers)
    assert asked == ["gemini-flash", "gemini-lite", "gemini-lite", "gemini-lite"]
    asked.clear()
    for i in range(6):
        llm.ask_json(f"rank test {i}", {}, i, time.time() + 60, need="steps")
    assert "gemini-flash" not in asked and len(set(asked)) == 3, "ranking is shared by the fast models"
    llm._slow.clear()


def test_both_providers_share_the_work(api, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x"); monkeypatch.setenv("GEMINI_API_KEY", "y")
    _, s = search(api)
    assert s["stats"]["llm_groq"] >= 1 and gemini_calls(s) >= 3


def test_one_provider_waits_for_its_rate_limit(api, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")
    world.limited["groq"] = 2
    _, s = search(api)
    assert s["stats"]["ai_ranked"] == 50 and s["stats"]["llm_rerouted"] == 2


def test_map_is_ready_before_the_ai(api, monkeypatch):
    seen = {}

    def slow_ai(companies, stats, *_):
        sid = api.get("/api/searches/" + current["id"]).json()
        seen.update(status=sid["status"], n=len(sid["companies"]), light=len(api.get(f"/api/searches/{current['id']}?companies=false").json()["companies"]))
    current = {}
    real = store.create_search
    monkeypatch.setattr(store, "create_search", lambda p: current.setdefault("id", real(p)))
    monkeypatch.setattr(llm, "rank", slow_ai)
    _, s = search(api)
    assert seen == {"status": "running", "n": 50, "light": 0} and s["status"] == "done" and not s["stats"].get("preview")


def test_sources_are_asked_in_parallel(api, monkeypatch):
    import threading
    both = threading.Barrier(3, timeout=5)  # breaks unless all are inside at the same time
    for module, name in ((sources, "osm_companies"), (sources, "wikidata_companies"), (jobs, "job_companies")):
        real = getattr(module, name)
        monkeypatch.setattr(module, name, lambda *a, real=real: (both.wait(), real(*a))[1])
    assert search(api)[1]["status"] == "done"


def test_ai_down_still_finishes(api, monkeypatch):
    import time
    monkeypatch.setenv("GROQ_API_KEY", "x")
    world.fail.add("groq")
    monkeypatch.setattr(llm, "cfg", lambda: {**main.cfg(), "ai_max_seconds": 6})
    started = time.time()
    _, s = search(api)
    assert s["status"] == "done" and len(s["companies"]) == 50 and time.time() - started < 15
    assert all(c["description_by"] == "rules" and c["score"] == c["rule_score"] for c in s["companies"])


def test_source_failures(api):
    world.fail.add("overpass")
    assert search(api)[1]["status"] == "done"  # second Overpass server takes over
    cache.r.flushdb(); world.fail.update({"overpass2"})
    s = search(api)[1]
    assert s["status"] == "failed" and "OpenStreetMap" in s["error"]
    cache.r.flushdb(); world.fail.clear(); world.fail.add("wikidata")
    s = search(api)[1]
    assert s["status"] == "done" and "Wikidata" in s["stats"]["warning"]
    cache.r.flushdb(); world.fail.clear(); world.fail.update({"jobs", "register"})
    s = search(api)[1]
    assert s["status"] == "done" and "job board" in s["stats"]["warning"] and s["stats"]["registered"] == 0


def test_ambiguous_and_unknown_city(api):
    assert len(api.get("/api/places", params={"q": "Neustadt"}).json()["places"]) == 2
    assert api.get("/api/places", params={"q": "Xyzzy"}).status_code == 404


def test_csv(api):
    sid, _ = search(api)
    r = api.get(f"/api/searches/{sid}/companies.csv")
    assert r.text.count("\n") == 51 and "nurnberg" in r.headers["content-disposition"] or "n-rnberg" in r.headers["content-disposition"]


def facts(text, kind="about"):
    return website.extract({"pages": {kind: {"url": "https://a.de", "text": text}}, "about": "", "error": ""})


@pytest.mark.parametrize("text,n", [
    ("Rund 250 Mitarbeiter arbeiten hier", 250), ("mehr als 1.200 Mitarbeitende weltweit", 1200), ("Im Jahr 2024 Mitarbeiter geehrt", None),
    ("über 8.000 engagierte Mitarbeiterinnen", 8000), ("3 Mitarbeiter", None), ("Telefon 0911 12345", None), ("100+ employees", 100), ("1,500 employees", 1500)])
def test_headcount(text, n):
    e = facts(text)["employees"]
    assert (e["value"] if e else None) == n


@pytest.mark.parametrize("text,name", [
    ("Geschäftsführer: Dr. Max Müller-Lang, Anna Beispiel", "Dr. Max Müller-Lang"), ("Vertreten durch die Geschäftsführung: Anna Beispiel Telefon 1", "Anna Beispiel"),
    ("Vorstand: Prof. Dr. Robert Muster (Vorsitz)", "Prof. Dr. Robert Muster"), ("Geschäftsführung Kontakt Telefon", None)])
def test_decision_maker(text, name):
    d = facts(text, "legal")["decision_maker"]
    assert (d["name"] if d else None) == name


def test_private_addresses_are_blocked(monkeypatch):
    monkeypatch.setattr(net, "TRANSPORT", None)
    for url in ("http://127.0.0.1:8000", "http://localhost", "http://192.168.1.1", "http://169.254.169.254/x", "file:///etc/passwd", "http://[::1]/"):
        assert not net.is_public(url), url


@pytest.mark.parametrize("text,address", [
    ("Impressum Muster GmbH Paumgartnerstraße 6-14, 90429 Nürnberg Telefon 0911", "Paumgartnerstraße 6-14, 90429 Nürnberg"),
    ("Muster GmbH & Co. KG Am Tullnaupark 8 | D-90402 Nürnberg Deutschland", "Am Tullnaupark 8, 90402 Nürnberg"),
    ("Angaben gemäß § 5 DDG Muster AG Lange Gasse 20 90403 Nürnberg Geschäftsführer: A", "Lange Gasse 20, 90403 Nürnberg")])
def test_address(text, address):
    assert facts(text, "legal")["addresses"] == [address]


def company(**kw):
    base = dict(name="Muster GmbH", legal_name="", domain="muster.de", website="https://www.muster.de", website_read=True, lat=49.45, lon=11.08,
                employees=None, employees_evidence=None, employees_wikidata=None, employees_source="", decision_maker=None, canteen_found=None,
                signals=[], job_ads=[], job_signal=None, open_jobs=0, about="", canteen={"value": "Unknown"}, rule_score=50, ai_fit=80, ai_reason="",
                description="", description_by="AI", checks=[])
    return {**base, **kw}


def checked(monkeypatch, text, **kw):
    monkeypatch.setattr(website, "pages_of", lambda url: {"home": {"url": "https://www.muster.de", "text": text}})
    co = company(**kw)
    recheck.check_facts(co, {"name": "Nürnberg", "lat": 49.4539, "lon": 11.0773}, 15)
    return co, {c["fact"]: c["ok"] for c in co["checks"]}


def test_recheck_facts(monkeypatch):
    url = "https://www.muster.de"
    text = "Muster hat mehr als 1.100 Mitarbeitende. Wir beraten Unternehmen mit mehr als 50 Mitarbeitern. Unsere Kantine ist geschlossen."
    ev = lambda n, e: dict(employees=n, employees_source="company website", employees_evidence={"value": n, "url": url, "evidence": e})
    co, ok = checked(monkeypatch, text, **ev(1100, "Muster hat mehr als 1.100 Mitarbeitende."))
    assert ok["Headcount"] and co["employees"] == 1100
    co, ok = checked(monkeypatch, text, **ev(50, "Wir beraten Unternehmen mit mehr als 50 Mitarbeitern."))
    assert not ok["Headcount"] and co["employees"] is None
    co, ok = checked(monkeypatch, text, **ev(900, "Muster hat 900 Mitarbeiter"))
    assert not ok["Headcount"], "a quote that is not on the page is removed"
    co, ok = checked(monkeypatch, text, canteen_found={"value": "yes", "evidence": "Unsere Kantine ist geschlossen.", "url": url})
    assert co["canteen_found"]["value"] == "no"
    co, ok = checked(monkeypatch, "Ganz andere Firma XY", about="x", signals=[{"type": "benefits", "label": "b", "evidence": "Ganz andere", "url": url}],
                     name="Beispielwerk GmbH", domain="xy.de")
    assert not ok["Website"] and not co["website_read"] and not co["signals"]


@pytest.mark.parametrize("name,ok", [("Unternehmensgeschichte Unternehmenspolitik", False), ("Dr. Renko Dirksen", True), ("Uwe Kapfenberger", True), ("Kontakt Nürnberg", False)])
def test_recheck_person(monkeypatch, name, ok):
    co, _ = checked(monkeypatch, "Muster Impressum Geschäftsführung " + name, decision_maker={"name": name, "role": "Geschäftsführung", "url": "https://www.muster.de"})
    assert bool(co["decision_maker"]) == ok


@pytest.mark.parametrize("text,problem", [
    ("Large firm with 1,100 employees.", ""), ("Over 1,000 employees in engineering.", ""), ("About 5,000 employees.", "the number 5,000"),
    ("Growing company.", "growth"), ("No specific growth is known.", ""), ("Moved to a new office.", "a new or moved site"),
    ("Offers benefits.", ""), ("Canteen status is unknown.", ""), ("Has its own canteen.", "a canteen"), ("Hiring an office manager.", "hiring")])
def test_ai_text_must_be_supported(text, problem):
    co = company(employees=1100, signals=[{"type": "benefits", "label": "Benefits", "evidence": "JobRad", "url": ""}])
    assert recheck.unsupported(co, text) == problem


def test_ungrounded_ai_answer_is_dropped(api, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "y")
    monkeypatch.setattr(world, "AI_TEXT", "Serves 987,654 happy customers.")
    _, s = search(api)
    assert s["status"] == "done" and s["stats"]["ai_rejected"] >= 50 and s["stats"]["ai_ranked"] == 0
    assert all("987,654" not in c["description"] and c["ai_fit"] is None and c["score"] <= c["rule_score"] for c in s["companies"])


def test_workflow_is_visible(api):
    world.fail.add("wikidata")
    _, s = search(api)
    steps = {x["id"]: x for x in s["workflow"]}
    assert [x["id"] for x in s["workflow"] if x["id"] != "widen"] == ["discover", "prerank", "research", "score", "recheck", "preview", "rerank", "ground", "save"]
    assert all(x["status"] == "done" for x in s["workflow"])
    parts = {p["id"]: p["status"] for p in steps["discover"]["parts"]}
    assert parts == {"discover.osm": "done", "discover.wikidata": "failed", "discover.jobs": "done"}
    assert "facts checked" in steps["recheck"]["summary"] and steps["research"]["log"]
    assert all(c["checks"] for c in s["companies"])
