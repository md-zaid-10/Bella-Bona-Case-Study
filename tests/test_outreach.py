"""Build 2: channels, drafts, approval, simulated call and CRM. All companies here are invented."""
import threading

import pytest

from tests.test_engine import world  # sets up the test database first
from app import call, crm, llm, outreach, store, website
from tests import fake_live

ORIGIN = {"origin": "http://testserver"}


@pytest.fixture(scope="module")
def voice_service():
    fake_live.start()


@pytest.fixture
def companies(api, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    for c in crm.everyone():
        crm.remove(str(c["id"]))
    ids = api.post("/api/crm/test-data").json()["ids"]
    return dict(zip(("software", "metal", "tax"), ids))


def get(api, cid):
    return api.get(f"/api/crm/{cid}").json()


def wait(api, cid, *stages):
    for _ in range(400):
        c = get(api, cid)
        if c["stage"] in stages:
            return c
        threading.Event().wait(0.03)
    raise AssertionError(f"still {c['stage']}: {c['error']}")


def draft(api, cid, channels, **k):
    assert api.post(f"/api/crm/{cid}/channels", json={"channels": channels, **k}).status_code == 200
    return wait(api, cid, "approval", "failed")


def test_channels_follow_the_data(api, companies):
    def suggested(key):
        return {o["id"] for o in get(api, companies[key])["options"] if o["suggested"]}
    assert suggested("software") == {"linkedin", "email", "phone"}     # digital company, fresh job ad
    assert suggested("metal") == {"letter", "linkedin", "phone"}      # industrial, no email, new site
    assert suggested("tax") == {"email", "ai_call"}                   # opted in, no street address
    options = {o["id"]: o for o in get(api, companies["software"])["options"]}
    assert not options["ai_call"]["possible"] and "opt-in" in options["email"]["lock"]
    assert not {o["id"]: o for o in get(api, companies["tax"])["options"]}["email"]["lock"]


def test_nothing_happens_without_a_person(api, companies):
    cid = companies["software"]
    assert outreach.waiting_for(cid) == "channels" and not get(api, cid)["steps"]
    assert api.post(f"/api/crm/{cid}/channels", json={"channels": ["ai_call"]}).status_code == 422, "no opt-in, no AI call"
    c = draft(api, cid, ["email", "linkedin"])
    assert outreach.waiting_for(cid) == "approval" and len(c["steps"]) == 5
    assert all(s["status"] == "draft" for s in c["steps"]) and c["status"] == "Draft ready"
    assert [s["day"] for s in c["steps"]] == sorted(s["day"] for s in c["steps"]) and c["steps"][0]["day"] == 0
    one = {c["steps"][0]["step"]: {"action": "approve"}}
    assert api.post(f"/api/crm/{cid}/review", json={"decisions": one}).status_code == 422, "every draft needs a decision"


def test_edit_reject_rewrite(api, companies):
    cid = companies["software"]
    c = draft(api, cid, ["email"])
    assert c["steps"][0]["body"].startswith("Guten Tag Erika Mustermann,") and "Team Bella&Bona" in c["steps"][0]["body"]
    assert not any("Mustermann" in p for p in world.llm_prompts), "names of people are not sent to the AI"
    api.post(f"/api/crm/{cid}/review", json={"decisions": {
        "email_1": {"action": "approve", "subject": "Mein Betreff", "body": "Mein Text"}, "email_2": {"action": "reject"},
        "email_3": {"action": "rewrite", "note": "shorter"}}})
    threading.Event().wait(0.3)
    c = wait(api, cid, "approval")
    by = {s["step"]: s for s in c["steps"]}
    assert (by["email_1"]["status"], by["email_1"]["body"]) == ("approved", "Mein Text") and by["email_2"]["status"] == "rejected"
    assert by["email_3"]["status"] == "draft" and "Neu:" in by["email_3"]["body"] and "shorter" in world.llm_prompts[-1]
    api.post(f"/api/crm/{cid}/review", json={"decisions": {"email_3": {"action": "approve", "body": by["email_3"]["body"], "subject": by["email_3"]["subject"]}}})
    c = wait(api, cid, "ready")
    assert c["status"] == "Approved" and "Nothing was sent" in c["log"][0]["text"]


@pytest.mark.parametrize("text,problem", [
    ("Wir haben 5.000 zufriedene Kunden.", "number without a source"), ("Das ist steuerfrei.", "not allowed"), ("Hallo [Name]", "placeholder"),
    ("Sie haben keine Kantine.", "nobody knows"), ("", "empty"), ("Als HR-Kollege interessiere ich mich für Benefits.", "role that is not true"),
    ("Unsere Mitarbeitenden bestellen einzeln.", "our employees"), ("Als Geschäftsführer interessiere ich mich für Ansätze.", "role that is not true"), ("Als Geschäftsführer von Bella&Bona interessiere ich mich für Sie.", "role that is not true"), ("As managing director, I care about culture.", "role that is not true"),
    ("Viele unserer Kunden betreiben bereits eine Kantine.", "other customers"), ("Als Geschäftsführer schätzen Sie kurze Wege.", None), ("Sie wachsen. Als Ansprechpartnerin für Benefits in Nürnberg wollte ich mich kurz vernetzen.", "role that is not true"), ("Als Nächstes möchte ich Ihnen den Rechner zeigen.", None), ("Als Arbeitgeber wachsen Sie, deshalb schreibe ich Ihnen.", None), ("Mehr als 300 Unternehmen nutzen unser Konzept.", None), ("Frage 1: Wie viele? Frage 2: Wann?", None), ("Als Finanzleiter schätzen Sie Planbarkeit.", None), ("Mahlzeiten kosten 7,90 bis 10,40 Euro.", None)])
def test_draft_checks(text, problem):
    issues = outreach.check_draft("email_1", text, crm.TEST_COMPANIES[0], outreach.conf())
    assert (problem is None and not issues) or any(problem in i for i in issues)


@pytest.mark.parametrize("who,channel", [("metal", "letter"), ("software", "linkedin"), ("software", "email"), ("metal", "phone"), ("tax", "ai_call")])
@pytest.mark.parametrize("action", ["approve", "edit", "reject", "rewrite"])
def test_a_person_decides_on_every_channel(api, companies, who, channel, action):
    cid = companies[who]
    c = draft(api, cid, [channel])
    assert c["stage"] == "approval" and {s["channel"] for s in c["steps"]} == {channel} and all(s["status"] == "draft" for s in c["steps"])
    old = {s["step"]: s["body"] for s in c["steps"]}
    say = {"approve": lambda s: {"action": "approve", "subject": s["subject"], "body": s["body"]}, "edit": lambda s: {"action": "approve", "subject": "", "body": "Von Hand"},
           "reject": lambda s: {"action": "reject"}, "rewrite": lambda s: {"action": "rewrite", "note": "shorter"}}[action]
    assert api.post(f"/api/crm/{cid}/review", json={"decisions": {s["step"]: say(s) for s in c["steps"]}}).status_code == 200
    if action == "rewrite":
        threading.Event().wait(0.3)
        c = wait(api, cid, "approval")
        assert outreach.waiting_for(cid) == "approval" and all(s["status"] == "draft" and "Neu:" in s["body"] != old[s["step"]] for s in c["steps"])
        return
    c = wait(api, cid, "ready")
    assert {s["status"] for s in c["steps"]} == {"rejected" if action == "reject" else "approved"}
    assert all(s["body"] == ("Von Hand" if action == "edit" else old[s["step"]]) for s in c["steps"])


def test_rewrite_that_changes_nothing_is_shown(api, companies, monkeypatch):
    from app import llm
    cid = companies["metal"]
    monkeypatch.setattr(llm, "ask_json", lambda *a, **k: {"steps": {"li_connect": {"body": "Guten Tag Max Beispiel, gern würde ich mich vernetzen."}, "li_message": {"body": "Danke."}, "li_followup": {"body": "Bis bald."}}})
    c = draft(api, cid, ["linkedin"])
    first = c["steps"][0]
    assert first["body"] == "Guten Tag Max Beispiel,\n\ngern würde ich mich vernetzen.", "one greeting only"
    api.post(f"/api/crm/{cid}/review", json={"decisions": {s["step"]: {"action": "rewrite", "note": "shorter"} for s in c["steps"]}})
    threading.Event().wait(0.3)
    assert all("unchanged, although you asked for a rewrite" in s["issues"] for s in wait(api, cid, "approval")["steps"])


@pytest.mark.parametrize("text,problem", [("Wir werden auch Fürth beliefern.", "not confirmed"), ("Fürth ist bald im Lieferradius.", "not confirmed"),
    ("Ein Menü mit täglich wechselnden Gerichten.", "weekly"), ("Wir eröffnen bald in Nürnberg. Ihr Büro ist in Fürth.", None)])
def test_no_invented_promises(text, problem):
    issues = outreach.check_draft("ai_call", text, crm.TEST_COMPANIES[2], outreach.conf())
    assert (problem is None and not issues) or any(problem in i for i in issues)


def test_the_voice_agent_uses_only_an_approved_briefing(api, companies):
    from app.call import Call
    cid = companies["tax"]
    body = draft(api, cid, ["ai_call"])["steps"][0]["body"]
    assert body not in Call(crm.get(cid), "de").prompt(), "not approved yet"
    api.post(f"/api/crm/{cid}/review", json={"decisions": {"ai_call": {"action": "approve", "subject": "", "body": "Frage nach den Bürotagen."}}})
    wait(api, cid, "ready")
    assert "approved by a person" in (p := Call(crm.get(cid), "de").prompt()) and "Frage nach den Bürotagen." in p


def test_drafts_without_ai(api, companies, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "")
    c = draft(api, companies["metal"], ["letter", "phone"])
    assert c["stage"] == "approval" and all(s["writer"] == "template" and s["body"] for s in c["steps"])


def talk(ws, until):
    """Collects messages until one of the wanted type arrives."""
    audio, last = 0, {}
    while True:
        m = ws.receive()
        if m.get("bytes"):
            audio += len(m["bytes"])
            continue
        import json
        j = json.loads(m["text"])
        last[j["type"]] = j
        if until(j):
            return audio, last


def test_voice_call_updates_the_crm(api, companies, voice_service, monkeypatch):
    fake_live.received.clear()
    cid = companies["software"]
    with api.websocket_connect(f"/api/crm/{cid}/call?language=en", headers=ORIGIN) as ws:
        audio, seen = talk(ws, lambda j: j["type"] == "state" and "recorded" in j["lines"][-1]["text"])
        assert seen["ready"]["engine"] == "gemini-3.8-live" and "AI assistant" in seen["state"]["lines"][0]["text"]
        for _ in range(3):
            ws.send_bytes(b"\0\0" * 960)
        audio, seen = talk(ws, lambda j: j["type"] == "state" and "which days" in j["lines"][-1]["text"].lower())
        assert audio > 0 and seen["state"]["objections"] == ["canteen"] and "interrupted" in seen
        assert "We already have a canteen." in [x["text"] for x in seen["state"]["lines"]]
        ws.send_json({"type": "text", "text": "That sounds too expensive"})
        talk(ws, lambda j: j["type"] == "state" and "tasting help" in j["lines"][-1]["text"])
        ws.send_json({"type": "text", "text": "bad slot"})
        _, seen = talk(ws, lambda j: j["type"] == "state" and "not available" in j["lines"][-1]["text"])
        assert seen["state"]["booking"] is None, "a slot that is not on the list cannot be booked"
        ws.send_json({"type": "text", "text": "yes please"})
        _, seen = talk(ws, lambda j: j["type"] == "done")
    c = get(api, cid)
    assert c["status"] == "Tasting booked" and c["next_step_date"] and c["call_summary"].startswith("Invented test call")
    assert c["objections"] == "canteen, too expensive" and c["calls"][0]["facts"]["headcount_on_site"] == "120"
    assert ".v1beta." in fake_live.uris[-1], "live voice does not exist under v1"
    setup = str(fake_live.received[0])
    assert "Mustermann" not in setup and "AI assistant" in setup and "book_appointment" in setup
    call_id = c["calls"][0]["id"]
    assert api.post(f"/api/crm/calls/{call_id}/recording", content=b"\x1aE\xdf\xa3" + b"0" * 5000).status_code == 200
    assert api.get(f"/api/crm/calls/{call_id}/recording").status_code == 200 and get(api, cid)["calls"][0]["recording"]
    assert "Tasting booked" in api.get("/api/crm/export.csv").text


def test_call_falls_back_to_text(api, companies, voice_service, monkeypatch):
    monkeypatch.setattr(fake_live, "refuse", True)
    cid = companies["tax"]
    with api.websocket_connect(f"/api/crm/{cid}/call", headers=ORIGIN) as ws:
        _, seen = talk(ws, lambda j: j["type"] == "say")
        assert seen["ready"]["voice"] is False and "not available" in seen["ready"]["reason"]
        ws.send_json({"type": "text", "text": "we have a canteen"})
        talk(ws, lambda j: j["type"] == "say")
        ws.send_json({"type": "text", "text": "yes"})
        talk(ws, lambda j: j["type"] == "done")
    c = get(api, cid)
    assert c["status"] == "Tasting booked" and c["objections"] == "canteen"


def test_call_only_from_our_own_page(api, companies):
    with pytest.raises(Exception):
        with api.websocket_connect(f"/api/crm/{companies['tax']}/call", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()


def test_import_from_the_map(api, companies, monkeypatch):
    place = api.get("/api/places", params={"q": "Nürnberg"}).json()["places"][0]
    monkeypatch.setenv("GEMINI_API_KEY", "")
    sid = api.post("/api/searches", json={"place": place, "refresh": True}).json()["id"]
    for _ in range(600):
        if api.get(f"/api/searches/{sid}?companies=false").json()["status"] == "done":
            break
        threading.Event().wait(0.05)
    # Opening a company on the map shows its channels, but only starting something adds it to the CRM.
    seen = api.get(f"/api/crm/map/{sid}/1").json()
    assert seen["id"] is None and len(seen["options"]) == 5 and seen["steps"] == [] and seen["stage"] == "channels"
    assert len(api.get("/api/crm").json()["companies"]) == 3, "looking does not add a company"
    assert api.get(f"/api/crm/map/{sid}/999").status_code == 404
    first = api.post("/api/crm/import", json={"search_id": sid, "ranks": [1]}).json()["ids"][0]
    c = draft(api, first, [next(o["id"] for o in seen["options"] if o["possible"])])
    again = api.get(f"/api/crm/map/{sid}/1").json()
    assert again["id"] == first and again["name"] == seen["name"] and again["steps"] and again["stage"] == "approval"
    other = crm.add({**crm.get(first)["data"], "city": "München"}, "test")
    assert other != first, "the same firm in another city is another contact"
    crm.remove(other)
    with store.pool.connection() as db:
        db.execute("UPDATE searches SET status='running' WHERE id=%s", (sid,))
    assert api.get(f"/api/crm/map/{sid}/1").status_code == 409, "ranks can still change"
    with store.pool.connection() as db:
        db.execute("UPDATE searches SET status='done' WHERE id=%s", (sid,))
    crm.remove(first)
    ids = api.post("/api/crm/import", json={"search_id": sid, "ranks": list(range(1, 11))}).json()["ids"]
    assert len(ids) == 10 and all(outreach.waiting_for(i) == "channels" for i in ids)
    assert all(get(api, i)["options"] for i in ids) and not get(api, ids[0])["is_test"]


def test_contact_data_keeps_only_general_addresses(monkeypatch):
    page = "Impressum Muster GmbH Telefon: 0911 / 123 45-0 E-Mail: max.muster@muster.de oder info(at)muster.de"
    monkeypatch.setattr(website, "cached_json", lambda *a: {"pages": {"legal": {"url": "u", "text": page}}, "contact": {"linkedin": "https://www.linkedin.com/company/muster", "mailto": ["erika@muster.de"], "tel": []}})
    assert website.contact_data("https://www.muster.de") == {"email": "info@muster.de", "phone": "0911 / 123 45-0", "linkedin": "https://www.linkedin.com/company/muster"}


def test_there_is_no_way_to_send():
    import pathlib
    code = "".join(p.read_text(encoding="utf-8") for p in pathlib.Path("app").glob("*.py")).lower()
    assert not any(w in code for w in ("smtplib", "sendmail", "sendgrid", "mailgun", "twilio", "api.linkedin.com", "aiosmtp"))


def test_texts_speak_about_the_city_of_the_map():
    row = {"name": "X", "city": "Potsdam", "rank": 3}
    assert outreach.launch_city(row) == "Potsdam" and "about to open in Potsdam" in outreach.facts_for("Potsdam")[-1] and "already delivers" in outreach.facts_for("München")[-1]
    assert outreach.launch_city(crm.TEST_COMPANIES[2]) == "Nürnberg", "the test companies are not from a map"
    text = lambda city: outreach._template("letter", {**crm.TEST_COMPANIES[0], "city": city, "rank": 1}, "de", "Bella&Bona")["body"]
    assert "bald in Potsdam" in text("Potsdam") and "bald in" not in text("München")


@pytest.mark.parametrize("text,found", [("Wir haben keine Kantine.", []), ("We do not have a canteen.", []), ("Wir haben schon eine Kantine.", ["canteen"]), ("No canteen, but it is too expensive.", ["too_expensive"])])
def test_no_canteen_is_not_an_objection(text, found):
    c = call.Call({"data": crm.TEST_COMPANIES[0], "id": "x"}, "de")
    c.heard("prospect", text, new=True)
    c.tool("log_objection", {"kind": "canteen"}) if not found else None
    assert c.objections == found
