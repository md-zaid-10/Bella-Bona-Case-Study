import pytest
from starlette.websockets import WebSocketDisconnect

CALL = "/api/crm/00000000-0000-0000-0000-000000000000/call?voice=false"


@pytest.fixture
def locked(api, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "richtig-lang")
    api.cookies.clear()
    yield api
    api.cookies.clear()


def test_open_without_a_password(api, monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    assert api.get("/api/crm").status_code == 200


def test_everything_is_locked(locked):
    for path in ("/", "/crm.html", "/api/crm", "/api/leads/script", "/api/recent", "/docs", "/openapi.json"):
        assert locked.get(path).status_code == 401, path
    assert locked.post("/api/searches", json={}).status_code == 401
    assert locked.get("/api/crm", auth=("x", "falsch")).status_code == 401
    for bad in ("Basic ???", "Basic", "Bearer richtig-lang"):
        assert locked.get("/api/crm", headers={"Authorization": bad}).status_code == 401
    assert locked.get("/api/crm", headers={"Cookie": "lead_engine=falsch"}).status_code == 401
    assert locked.get("/healthz").text == "ok"


def test_password_then_cookie(locked):
    r = locked.get("/api/crm", auth=("anyone", "richtig-lang"), headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 200 and "Secure" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
    locked.cookies.clear()
    assert locked.get("/", auth=("anyone", "richtig-lang")).status_code == 200
    assert locked.get("/api/crm").status_code == 200, "the cookie is enough"


def test_call_is_locked_too(locked):
    with pytest.raises(WebSocketDisconnect) as e:
        with locked.websocket_connect(CALL):
            pass
    assert e.value.code == 1008
