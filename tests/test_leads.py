"""Build 4: the calculation, the Google script (run with stand-ins), leads into the CRM and the link to ads and calls. All data is invented."""
import json
import random
import shutil
import subprocess
import uuid

import httpx
import pytest

from tests.test_engine import world  # sets up the test database first
from app import ads, crm, leads, outreach
from app.config import ROOT


@pytest.fixture
def desk(api, monkeypatch, tmp_path):
    monkeypatch.setattr(leads, "SETTINGS", tmp_path / "s.json")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    with leads.pool.connection() as c:
        c.execute("DELETE FROM leads")
    for c in crm.everyone():
        crm.remove(str(c["id"]))
    return api


def lead(**k):
    return {"id": str(uuid.uuid4()), "name": "Erika Mustermann", "company": "Testfirma Lunch GmbH", "email": "erika@beispiel.example", "headcount": 120, "role": "HR / People", "tasting": True, "call": False, "phone": "",
            "people": 80, "days": 3, "price": 9.2, "subsidy": 4.5, "language": "de", "consent": True, "consent_text": "ja", "ad": "", "city": "", "website": ""} | k


def google(calls, script=None):
    if not shutil.which("node"):
        pytest.skip("needs node")
    r = subprocess.run(["node", str(ROOT / "tests" / "fake_google.js")], input=json.dumps({"script": script or leads.script(), "calls": calls}), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout)


@pytest.mark.parametrize("price,subsidy,pays,taxed,tax", [(9.2, 4.5, 4.7, 0, 0), (9.2, 7.8, 1.4, 3.3, 766), (7.9, 7.8, .1, 4.6, 1068), (10.4, 0, 10.4, 0, 0), (9.2, 4.6, 4.6, .1, 23)])
def test_calculation(price, subsidy, pays, taxed, tax):
    x = leads.lunch(80, 3, price, subsidy)  # 880 meals a month
    assert (x["meals"], x["pays"], x["taxed"], x["tax"]) == (880, pays, taxed, tax) and x["cost"] == round(880 * subsidy) + tax
    assert leads.lunch(80, 3, price, x["best"])["taxed"] == 0, "the suggested split is free of wage tax"


def test_page_script_and_app_calculate_the_same(desk):
    rng = random.Random(1)
    cases = [dict(people=rng.randrange(5, 501, 5), days=rng.randint(1, 5), price=round(rng.randint(79, 104) / 10, 2), subsidy=round(rng.randint(0, 78) / 10, 2)) for _ in range(300)]
    for c, js in zip(cases, google([["lunch", c] for c in cases])["results"]):
        assert js == pytest.approx(leads.lunch(**c)), c


def test_a_local_lead_lands_in_the_crm(desk):
    x = lead(call=True, phone="0911 123456", ad="012", city="Potsdam")
    assert desk.post("/api/leads", json=x).json() == {"ok": True, "test": True}
    desk.post("/api/leads", json=x)  # a double click
    rows = desk.get("/api/crm").json()["companies"]
    assert len(rows) == 1
    c = desk.get(f"/api/crm/{rows[0]['id']}").json()
    assert c["is_test"] and c["consent"] == ["email", "ai_call"] and c["persona"].startswith("HR") and c["next_step"].startswith("AI call back") and c["next_step_date"]
    assert c["data"]["lead"]["cost"] == 3960 and "AD-012" in c["source"] and "no email sent" in str(c["log"]) and c["stage"] == "channels"
    options = {o["id"]: o for o in c["options"]}
    assert options["ai_call"]["possible"] and options["ai_call"]["suggested"] and not options["email"]["lock"], "the consent unlocks the channels"
    assert outreach.launch_city(c["data"]) == "Potsdam" and "TEST Testfirma Lunch" in desk.get("/api/crm/export.csv").text


def test_drafts_and_call_work_for_an_inbound_lead(desk):
    desk.post("/api/leads", json=lead(call=True, phone="0911 123456"))
    cid = desk.get("/api/crm").json()["companies"][0]["id"]
    assert desk.post(f"/api/crm/{cid}/channels", json={"channels": ["email", "ai_call"]}).status_code == 200
    import threading
    for _ in range(300):
        c = desk.get(f"/api/crm/{cid}").json()
        if c["stage"] == "approval":
            break
        threading.Event().wait(.03)
    assert c["stage"] == "approval" and len(c["steps"]) == 4
    with desk.websocket_connect(f"/api/crm/{cid}/call?language=en&voice=false", headers={"origin": "http://testserver"}) as ws:
        assert ws.receive_json()["type"] == "ready"


@pytest.mark.parametrize("bad", [{"consent": False}, {"email": "x@y"}, {"name": ""}, {"headcount": 0}, {"id": "1"}, {"subsidy": 99}])
def test_bad_leads_are_refused(desk, bad):
    assert desk.post("/api/leads", json=lead(**bad)).status_code == 422 and desk.get("/api/crm").json()["companies"] == []


def test_bots_get_a_thank_you_and_nothing_else(desk):
    assert desk.post("/api/leads", json=lead(website="http://spam")).json()["ok"] and desk.get("/api/crm").json()["companies"] == []


def test_google_script_in_test_mode_mails_only_the_owner(desk):
    x = lead(name="=HYPERLINK(1)", ad="7")
    r = google([["setup", None], ["setup", None], ["lead", x], ["lead", x], ["lead", lead(email=x["email"])], ["lead", lead(website="x")], ["lead", lead(consent=False)], ["lead", lead(name="http://spam.example")], ["doGet", None],
                ["doPost", {"secret": "wrong"}], ["doPost", {"secret": leads.settings()["secret"], "known": []}], ["doPost", {"secret": leads.settings()["secret"], "known": [x["id"]]}]])
    res = r["results"]
    assert {m["to"] for m in r["mails"]} == {"owner@example.com"}, "no visitor and no company gets an email in test mode"
    assert sum("Ergebnis" in m["subject"] for m in r["mails"]) == 1 and "rund 3.960 €" in next(m["body"] for m in r["mails"] if "Ergebnis" in m["subject"])
    assert sum("ready" in m["subject"] for m in r["mails"]) == 1, "setup works once"
    assert len(r["sheets"]["Leads"]) == 3 and len(r["sheets"]["Tasks"]) == 3 and r["sheets"]["Leads"][1][2] == "'=HYPERLINK(1)"
    assert res[2] == {"ok": True, "test": True} and res[6] == {"ok": False} and res[7] == {"ok": False}
    assert "Was kostet" in res[8] and "vendor/" not in res[8], "the page is complete and loads nothing from elsewhere"
    assert json.loads(res[9])["ok"] is False and len(json.loads(res[10])["leads"]) == 2 and len(json.loads(res[11])["leads"]) == 1


def test_google_script_after_test_mode(desk):
    r = google([["lead", lead()], ["lead", lead(email="b@beispiel.example", language="en", subsidy=7.8)]], leads.script().replace("TEST_MODE = true", "TEST_MODE = false"))
    assert [m["to"] for m in r["mails"]] == ["erika@beispiel.example", "owner@example.com", "b@beispiel.example", "owner@example.com"] and "€7,630" in r["mails"][2]["body"]


def test_rows_from_the_sheet_reach_the_crm(desk, monkeypatch):
    a, b = lead(company="Testfirma Blatt AG", phone=911123456, call=True, ad=12), {"id": str(uuid.uuid4()), "name": "broken"}
    seen = []

    def sheet(req):
        body = json.loads(req.content)
        seen.append(body)
        return httpx.Response(200, json={"ok": body["secret"] == leads.settings()["secret"], "test": True, "leads": [x for x in (b, a) if x["id"] not in body["known"]]})
    monkeypatch.setattr(leads, "client", lambda t: httpx.Client(transport=httpx.MockTransport(sheet)))
    assert desk.put("/api/leads/link", json={"url": "https://example.com/exec"}).status_code == 422
    r = desk.put("/api/leads/link", json={"url": "https://script.google.com/macros/s/" + "A" * 40 + "/exec"}).json()
    assert r["new"] == 1 and "could not be read" in r["problem"]
    assert desk.post("/api/leads/check").json()["new"] == 0 and a["id"] in seen[-1]["known"]
    c = desk.get("/api/crm").json()["companies"]
    assert [x["name"] for x in c] == ["Testfirma Blatt AG"]


def test_a_dead_sheet_breaks_nothing(desk, monkeypatch):
    def down(req):
        raise httpx.ConnectTimeout("down")
    monkeypatch.setattr(leads, "client", lambda t: httpx.Client(transport=httpx.MockTransport(down)))
    leads.save({**leads.settings(), "url": "https://script.google.com/macros/s/x/exec"})
    assert leads.pull() == 0 and "could not be read" in desk.get("/api/leads").json()["problem"] and desk.get("/api/crm").status_code == 200


def test_a_known_company_keeps_its_data(desk):
    cid = crm.add({**crm.TEST_COMPANIES[1], "rank": 4}, "the map", is_test=True)
    outreach.begin(cid)
    desk.post("/api/leads", json=lead(company=crm.TEST_COMPANIES[1]["name"], city="Nürnberg", call=True, phone="0911 1"))
    c = desk.get(f"/api/crm/{cid}").json()
    assert len(desk.get("/api/crm").json()["companies"]) == 1 and c["data"]["canteen"]["value"] == "Yes" and c["data"]["signals"][0]["type"] == "inbound" and "ai_call" in c["consent"]


def test_leads_are_credited_to_the_ad(desk):
    desk.post("/api/leads", json=lead(ad="ad-999999")); desk.post("/api/leads", json=lead(company="Testfirma Zwei"))
    r = desk.get("/api/leads").json()["ads"]
    assert {(x["ad"], x["headline"], x["leads"]) for x in r} == {("AD-999999", "Ad not found", 1), ("", "Direct visit", 1)}
    desk.delete("/api/crm/" + next(c["id"] for c in desk.get("/api/crm").json()["companies"] if c["name"] == "Testfirma Zwei"))
    assert len(desk.get("/api/leads").json()["ads"]) == 1, "a removed company does not count any more"
