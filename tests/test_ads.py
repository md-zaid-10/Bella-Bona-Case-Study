"""Build 3: briefs, texts, checks, choice, folder and the winner loop. The AI is simulated; one test really draws."""
import csv
import random
import shutil
import subprocess
import threading

import pytest

from tests.test_engine import world  # sets up the test database first
from app import ad_render, ads, llm, outreach, store


class FakeStudio:
    """Writes small placeholder files instead of starting a browser."""
    faults: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def draw(self, ad, base, voice):
        names = [f"{base.name}.mp4", f"{base.name}_cover.png"] if ad["format"] in ("video", "audio") else [f"{base.name}_{i}.png" for i in range(1, 5 if ad["format"] == "carousel" else 3)]
        for n in names:
            (base.parent / n).write_bytes(b"x")
        return names, [v for k, v in self.faults.items() if k in ad["copy"]["headline"]], "Voice: test"


@pytest.fixture
def studio(api, monkeypatch, tmp_path):
    monkeypatch.setattr(ads, "OUT", tmp_path)
    monkeypatch.setattr(ad_render, "Studio", FakeStudio)
    monkeypatch.setattr(FakeStudio, "faults", {})
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(llm, "_blocked", {})
    monkeypatch.setitem(world.AD_MODE, "bad", "")
    ads._q("DELETE FROM ad_runs")
    return tmp_path


def wait(api, rid, n=None):
    for _ in range(600):
        r = api.get(f"/api/ads/runs/{rid}").json()
        if r["stage"] in ("choose", "failed") and (n is None or len(r["ads"]) == n) and ads.waiting(rid):
            return r
        threading.Event().wait(0.03)
    raise AssertionError(f"still {r['stage']}: {r['error']}")


def make(api, **k):
    r = api.post("/api/ads", json=k)
    assert r.status_code == 200, r.text
    return wait(api, r.json()["id"])


def test_four_options_and_nothing_is_kept_without_a_person(api, studio):
    r = make(api)
    assert len(r["ads"]) == 4 and all(a["status"] == "ready" and not a["chosen"] for a in r["ads"])
    assert len({a["angle"] for a in r["ads"]}) == 4 and len({a["format"] for a in r["ads"]}) == 3
    assert not list((studio / "chosen").glob("*"))
    pick = r["ads"][1]
    assert api.post(f"/api/ads/runs/{r['id']}/keep", json={"ids": [pick["id"]]}).status_code == 200
    r = wait(api, r["id"])
    assert [a["id"] for a in r["ads"] if a["chosen"]] == [pick["id"]] and len(list((studio / "chosen").glob("*"))) == len(pick["files"])
    assert [a["id"] for a in api.get("/api/ads/chosen").json()["ads"]] == [pick["id"]]


def test_create_more_keeps_the_old_ads_and_the_choice(api, studio):
    r = make(api)
    api.post(f"/api/ads/runs/{r['id']}/keep", json={"ids": [r["ads"][0]["id"]]}); wait(api, r["id"])
    assert api.post(f"/api/ads/runs/{r['id']}/more", json={"angle": "weather", "persona": "workplace", "media": "video", "n": 4, "hook": "Heiter bis hungrig"}).status_code == 200
    r2 = wait(api, r["id"], 8)
    new = r2["ads"][4:]
    assert all((a["angle"], a["format"], a["round"]) == ("weather", "video", 2) for a in new) and r2["ads"][0]["chosen"]
    assert len({a["copy"]["headline"] for a in new}) == 4 and any("Heiter bis hungrig" in p for p in world.llm_prompts)


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5])
@pytest.mark.parametrize("media,kinds", [("image", {"static", "carousel"}), ("video", {"video"}), ("both", {"static", "carousel", "video"})])
def test_number_and_media_are_the_users_choice(api, studio, n, media, kinds):
    a = make(api, n=n, media=media)["ads"]
    got = [x["format"] for x in a]
    assert len(a) == n and set(got) <= kinds and len({x["angle"] for x in a}) == n
    if media == "both" and n > 1:
        assert "video" in got and set(got) & {"static", "carousel"}, "both means both"


def test_at_most_five(api, studio):
    assert api.post("/api/ads", json={"n": 6}).status_code == 422 and api.post("/api/ads", json={"n": 0}).status_code == 422
    assert api.post("/api/ads", json={"media": "hologram"}).status_code == 422


def test_own_idea(api, studio, monkeypatch):
    r = make(api, idea="Einladung zum Tasting im Februar", persona="hr")
    assert all(a["angle"] == "custom" and a["angle_label"] == "Own idea" and a["persona"].startswith("HR") for a in r["ads"])
    assert any("Einladung zum Tasting im Februar" in p for p in world.llm_prompts)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    assert api.post("/api/ads", json={"idea": "x"}).status_code == 422, "an own idea needs the AI"


def test_batch_of_30(api, studio):
    r = make(api, kind="batch")
    a = r["ads"]
    assert len(a) == 30 and len({x["angle"] for x in a}) == 12 and len({x["format"] for x in a}) == 4 and len({(x["angle"], x["format"]) for x in a}) == 30
    listed = api.get("/api/ads").json()["runs"][0]
    assert (listed["city"], listed["images"], listed["videos"]) == ("Nürnberg", 20, 10) and listed["created_at"]
    folder = studio / r["folder"]
    rows = list(csv.DictReader(open(folder / "creatives.csv", encoding="utf-8-sig")))
    assert len(rows) == 30 and all(x["angle"] and x["persona"] and x["hook"] and x["files"] for x in rows) and len({x["id"] for x in rows}) == 30
    assert all((folder / f).is_file() for x in rows for f in x["files"].split("; ")) and "30 creatives" in (folder / "overview.html").read_text()


def test_batch_stays_30_when_a_map_is_open(studio):
    segments = [{"angle": a, "persona": "hr", "why": f"map says {a}"} for a in ("weggla", "subsidy")]
    for city, angles in (("Nürnberg", 12), ("Potsdam", 11)):
        segs = [x for x in segments if x["angle"] in ads.angles_for(city)]
        plan = ads.plan_ads({"kind": "batch", "n": 30, "city": city, "media": "both", "segments": segs, "rank": 1}, 1)
        assert len(plan) == 30 == len({(p["angle"], p["format"]) for p in plan}) and len({p["angle"] for p in plan}) == angles
        assert all(p["why"] == f"map says {p['angle']}" for p in plan if p["angle"] in {s["angle"] for s in segs})


def test_without_ai_the_example_texts_are_used(api, studio, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    r = make(api, kind="batch")
    assert all(a["status"] == "ready" and a["writer"] == "example text" for a in r["ads"])
    for k in {a["angle"] for a in r["ads"]}:
        heads = [a["copy"]["headline"] for a in r["ads"] if a["angle"] == k]
        assert len(set(heads)) == len(heads), "each format of an angle gets another hook"


@pytest.mark.parametrize("bad,problem", [("Kunden sagen: lecker!", "customer quote"), ("Spart 30 % Zeit.", "percentage"), ("Jetzt in Nürnberg.", "already served"), ("UNSINN", "makes no sense"), ("Ein Kulturerut.", "Kulturerut"), ("Die WhatsApp-Falle.", "another brand")])
def test_bad_ai_text_is_caught_and_rewritten(api, studio, monkeypatch, bad, problem):
    monkeypatch.setitem(world.AD_MODE, "bad", bad)
    r = make(api)
    for a in r["ads"]:
        assert a["status"] == "ready" and bad not in str(a["copy"]) and "neu" in a["copy"]["headline"] and any(problem in c for c in a["checks"]["caught"])


def test_a_picture_that_does_not_fit_gets_the_example_text(api, studio, monkeypatch):
    monkeypatch.setattr(FakeStudio, "faults", {"KI ": "text does not fit: test"})
    r = make(api)
    assert all(a["writer"] == "example text" and a["checks"]["replaced"] and not a["checks"]["look"] for a in r["ads"])


def test_edit_and_redo(api, studio):
    r = make(api)
    a = r["ads"][0]
    body = {**{k: a["copy"][k] for k in ("headline", "sub", "cta", "caption", "voice", "slides", "rows")}, "headline": "Mein eigener Titel"}
    url = f"/api/ads/runs/{r['id']}/ads/{a['id']}"
    assert api.post(url + "/edit", json=body).status_code == 200
    b = wait(api, r["id"])["ads"][0]
    assert (b["copy"]["headline"], b["status"], b["writer"]) == ("Mein eigener Titel", "ready", "you") and b["version"] == a["version"] + 1
    api.post(url + "/edit", json={**body, "sub": "★★★★★ sagen unsere Kunden"})
    b = wait(api, r["id"])["ads"][0]
    assert b["status"] == "blocked" and b["checks"]["problems"]
    assert api.post(f"/api/ads/runs/{r['id']}/keep", json={"ids": [a["id"]]}).status_code == 422, "a blocked ad cannot be chosen"
    api.post(url + "/redo", json={"note": "trockener"})
    b = wait(api, r["id"])["ads"][0]
    assert b["status"] == "ready" and "trockener" in world.llm_prompts[-2] + world.llm_prompts[-1] and "neu" in b["copy"]["headline"]


def test_the_writer_gets_an_example_and_cannot_invent_a_button(api, studio, monkeypatch):
    real = world._fake_ad
    monkeypatch.setattr(world, "_fake_ad", lambda spec, prompt: {**real(spec, prompt), "cta": "Jetzt kaufen"})
    r = make(api)
    assert {a["copy"]["cta"] for a in r["ads"]} <= {"Team-Tasting anfragen", "Zuschuss berechnen"}
    assert any("example_of_the_quality_wanted" in p for p in world.llm_prompts[-4:])


def test_system_prompt_is_used(api, studio, monkeypatch):
    seen = []
    monkeypatch.setattr(llm, "ask_json", lambda prompt, *a, **k: seen.append(k.get("system")))
    make(api)
    assert seen[0] == ads.system_prompt() and "Senior Ad Designer" in seen[0]


RULES = [("sub", "Mahlzeiten ab 4,99 €.", "without a source"), ("sub", "7,80 € Zuschuss pro Tag.", "bis zu"), ("headline", "Steuerfrei essen.", "not allowed"), ("sub", "Kostenloses Mittagessen für alle.", "only the tasting"),
         ("headline", "x" * 60, "limit"), ("sub", "Revolutionäres Mittagessen.", "buzzword"), ("caption", "Ausgezeichnet: Testsieger!", "award"), ("cta", "", "empty"), ("sub", "5000 Firmen essen mit.", "without a source"),
         ("sub", "Über 25 Gerichte pro Woche.", "about 25"), ("sub", "Nachhaltig verpackt.", "green claim"), ("headline", "Post-it-Post vom Kühlschrank.", "another brand"), ("sub", "Ab morgen kommt das Essen frisch.", "start date"),
         ("sub", "Um 12 Uhr ist Essen da.", None), ("sub", "Kostenloses Team-Tasting, bald in Nürnberg.", None), ("headline", "Liste_v7.xlsx", None)]


@pytest.mark.parametrize("field,text,problem", RULES)
def test_rules(field, text, problem):
    bad = ads.check_rules({**ads.example("calendar"), field: text}, "calendar", "static")
    assert (problem is None and not bad) or any(problem in b for b in bad), bad


def test_the_receipt_may_state_its_own_total():
    x = ads.example("receipt")
    assert ads.check_rules({**x, "caption": "48 Minuten Pause, 9 davon Essen."}, "receipt", "static") == []
    assert ads.check_rules({**x, "caption": "50 Minuten Pause."}, "receipt", "static")


def test_every_example_passes_the_rules():
    c = ads.conf()
    for k, a in c["angles"].items():
        assert a["persona"] in outreach.conf()["personas"]
        for i in range(len(a["hooks"])):
            for f in c["formats"]:
                assert ads.check_rules(ads.example(k, i), k, f) == [], (k, i, f)


def test_winners_come_back(api, studio):
    assert api.post("/api/ads", json={"winners": True}).status_code == 422, "no results yet"
    r = make(api, kind="batch")
    good = {"fridge", "list"}
    for a in r["ads"]:
        ok = api.put(f"/api/ads/{a['id']}/result", json={"views": 9000, "clicks": 120, "leads": 40 if a["angle"] in good else 1})
        assert ok.status_code == 200
    assert api.put(f"/api/ads/{r['ads'][0]['id']}/result", json={"views": 10, "clicks": 20, "leads": 1}).status_code == 422
    assert {x["angle"] for x in api.get("/api/ads/results").json()["angles"][:2]} == good
    picks = [p for s in range(40) for p in ads.draw_winners(4, random.Random(s))]
    won = [p for p in picks if p[2] == "winner"]
    assert len(won) == 120 and sum(p[0] in good for p in won) > 100, "proven angles return"
    assert {f for s in range(20) for _, f, _ in ads.draw_winners(4, random.Random(s), ["video"])} == {"video"}
    assert all(len({(a, f) for a, f, _ in ads.draw_winners(4, random.Random(s))}) == 4 for s in range(20))


def test_simulated_results_are_marked(api, studio):
    r = make(api)
    out = api.post("/api/ads/results/simulate", json={"ids": [a["id"] for a in r["ads"]]}).json()
    assert out["simulated"] and len(out["ads"]) == 4 and all(x["simulated"] for x in out["ads"])
    assert api.delete("/api/ads/results/simulated").json()["ads"] == []


def test_files_cannot_be_read_from_elsewhere(api, studio):
    a = make(api)["ads"][0]
    assert api.get(f"/api/ads/file/{a['id']}/{a['files'][0]}").status_code == 200
    assert api.get(f"/api/ads/file/{a['id']}/creatives.csv").status_code == 404
    assert api.get(f"/api/ads/file/{a['id']}/..%2F..%2F.env").status_code == 404


def test_a_stopped_round_can_continue(api, studio, monkeypatch):
    real = ads.ad_render.Studio

    class Broken(FakeStudio):
        def __enter__(self):
            raise RuntimeError("Google Chrome was not found")
    monkeypatch.setattr(ad_render, "Studio", Broken)
    rid = api.post("/api/ads", json={}).json()["id"]
    for _ in range(300):
        r = api.get(f"/api/ads/runs/{rid}").json()
        if r["stage"] == "failed":
            break
        threading.Event().wait(0.03)
    assert "Chrome" in r["error"] and len(r["ads"]) == 4
    monkeypatch.setattr(ad_render, "Studio", real)
    assert api.post(f"/api/ads/runs/{rid}/resume").status_code == 200
    r = wait(api, rid)
    assert r["stage"] == "choose" and len(r["ads"]) == 4 and all(a["status"] == "ready" for a in r["ads"])


@pytest.mark.skipif(not (shutil.which("google-chrome") or shutil.which("chrome") or __import__("pathlib").Path("/Applications/Google Chrome.app").exists()), reason="needs Chrome")
def test_real_pictures_and_video(tmp_path, monkeypatch):
    monkeypatch.setattr(ad_render, "speak", lambda *a: "")
    c = ads.conf()
    with ad_render.Studio() as s:
        job = lambda k, f, i=0, **x: {"template": k, "format": f, "copy": {**ads.example(k, i), **x}, "colors": c["angles"][k]["colors"]}
        for k, a in c["angles"].items():
            for i in range(len(a["hooks"])):
                assert s.draw(job(k, "static", i), tmp_path / f"{k}{i}", c["voice"])[1] == [], (k, i)
            assert s.draw(job(k, "carousel"), tmp_path / k, c["voice"])[1] == [], k
        assert s.draw(job("list", "static", rows=[["Abteilungsleitungsbüro", "x" * 90]] * 4), tmp_path / "bad", c["voice"])[1], "text that does not fit is noticed"
        files, faults, _ = s.draw(job("debate", "video"), tmp_path / "v", c["voice"])
    import imageio_ffmpeg
    info = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-i", str(tmp_path / files[0])], capture_output=True, text=True).stderr
    assert faults == [] and "1080x1920" in info and "h264" in info


# ---------------------------------------------------------------- connected to the map (Build 1)
@pytest.fixture(scope="module")
def nuremberg(api):
    place = api.get("/api/places", params={"q": "Nürnberg"}).json()["places"][0]
    sid = api.post("/api/searches", json={"place": place, "refresh": True}).json()["id"]
    for _ in range(900):
        if api.get(f"/api/searches/{sid}?companies=false").json()["status"] == "done":
            return sid
        threading.Event().wait(0.05)
    raise AssertionError("search not finished")


@pytest.mark.parametrize("company,angles", [
    ({"signals": [{"type": "job_ad_office_hr"}], "employees": 300}, ["job_ad", "five_tastes"]), ({"signals": [{"type": "new_site"}], "employees": 80}, ["canteen", "debate"]),
    ({"signals": [{"type": "new_site"}], "employees": 80, "canteen": {"value": "Yes"}}, ["debate"]), ({"signals": [], "employees": None}, ["weggla"])])
def test_situations_follow_the_data(company, angles):
    assert [s["angle"] for s in ads.segments_of(company, "Nürnberg")] == angles


def test_the_map_suggests_ads(api, studio, nuremberg):
    r = api.get("/api/ads/ideas").json()
    assert r["search_id"] == nuremberg and r["ideas"] and [x["count"] for x in r["ideas"]] == sorted((x["count"] for x in r["ideas"]), reverse=True)
    companies = store.get_companies(nuremberg)
    for x in r["ideas"]:
        assert x["total"] == len(companies) and x["count"] == sum(x["signal"] in [s["signal"] for s in ads.segments_of(c, "Nürnberg")] for c in companies)
    made = make(api, search_id=nuremberg, n=3)
    assert [a["angle"] for a in made["ads"]] == [x["angle"] for x in r["ideas"][:3]] and "companies on the map" in made["ads"][0]["why"]


def test_ads_for_companies_like_one_never_name_it(api, studio, nuremberg):
    c = next(c for c in store.get_companies(nuremberg) if len(ads.segments_of(c, "Nürnberg")) > 1)
    url = f"/api/ads/fit/{nuremberg}/{c['rank']}"
    assert api.get(url).json()["ads"] == [] and api.get(url).json()["segments"]
    world.llm_prompts.clear()
    r = make(api, search_id=nuremberg, rank=c["rank"], n=4)
    assert {a["angle"] for a in r["ads"]} <= {s["angle"] for s in ads.segments_of(c, "Nürnberg")} and c["name"] in r["brief"]["basis"]
    assert any("target_group" in p for p in world.llm_prompts) and not any(c["name"] in p for p in world.llm_prompts), "the writer never gets a company name"
    assert not any(c["name"] in str(a["copy"]) + str(a["files"]) for a in r["ads"])
    fit = api.get(url).json()["ads"]
    assert fit and len({a["angle"] for a in fit}) == len(fit)
    api.post(f"/api/ads/runs/{r['id']}/keep", json={"ids": [r["ads"][0]["id"]]}); wait(api, r["id"])
    assert api.get(url).json()["ads"][0]["id"] == r["ads"][0]["id"], "a chosen ad comes first"


def test_the_users_angle_wins_over_the_suggestion(api, studio, nuremberg):
    r = make(api, search_id=nuremberg, angle="diary", persona="ceo", n=2)
    assert {a["angle"] for a in r["ads"]} == {"diary"}


def test_another_city(api, studio, nuremberg):
    with store.pool.connection() as db:
        db.execute("UPDATE searches SET city='Potsdam' WHERE id=%s", (nuremberg,))
    try:
        r = api.get(f"/api/ads/ideas?search_id={nuremberg}").json()
        assert r["city"] == "Potsdam" and r["ideas"] and "weggla" not in {x["angle"] for x in r["ideas"]} and "Nürnberg" in r["cities"]
        world.llm_prompts.clear()
        made = make(api, search_id=nuremberg, n=5)
        assert {a["city"] for a in made["ads"]} == {"Potsdam"} and "potsdam" in made["folder"]
        assert not any("Nürnberg" in str(a["copy"]) for a in made["ads"]) and any("Bald in Potsdam" in a["copy"]["voice"] for a in made["ads"])
        assert "about to open in Potsdam" in world.llm_prompts[0] and "Nuremberg" not in world.llm_prompts[0]
        assert all(a["city"] == "Potsdam" for a in api.get(f"/api/ads/fit/{nuremberg}/1").json()["ads"])
        assert api.post("/api/ads", json={"city": "Potsdam", "angle": "weggla"}).status_code == 422
        batch = make(api, kind="batch", city="Potsdam")
        assert len(batch["ads"]) == 30 and len({a["angle"] for a in batch["ads"]}) == 11 and len({(a["angle"], a["format"]) for a in batch["ads"]}) == 30
    finally:
        with store.pool.connection() as db:
            db.execute("UPDATE searches SET city='Nürnberg' WHERE id=%s", (nuremberg,))


def test_no_launch_ads_where_bella_bona_already_delivers(api, studio):
    assert api.post("/api/ads", json={"city": "München"}).status_code == 422


def test_rules_know_the_city():
    x = ads.example("calendar", 0, "Potsdam")
    assert ads.check_rules(x, "calendar", "static", "Potsdam") == [] and ads.check_rules(x, "calendar", "static", "Trier") == []
    assert ads.check_rules({**x, "sub": "Jetzt in Potsdam."}, "calendar", "static", "Potsdam") and ads.check_rules(ads.example("calendar"), "calendar", "static", "Potsdam")
