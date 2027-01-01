"""Web API of the CRM page."""
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import call, crm, outreach, store, website
from .config import ROOT

router = APIRouter(prefix="/api/crm")
workers = ThreadPoolExecutor(4)
RECORDINGS = ROOT / "data" / "recordings"
ChannelId = Literal["letter", "linkedin", "email", "phone", "ai_call"]


def _get(cid: UUID) -> dict:
    row = crm.get(str(cid))
    if not row:
        raise HTTPException(404, "This company is not in the CRM.")
    return row


@router.get("")
def overview():
    return {"statuses": crm.STATUSES, "companies": [
        {"id": str(c["id"]), "name": c["name"], "is_test": c["is_test"], "stage": c["stage"], "status": c["status"], "next_step": c["next_step"],
         "next_step_date": c["next_step_date"], "industry": c["data"].get("industry", ""), "score": c["data"].get("score")} for c in crm.everyone()]}


@router.get("/export.csv")
def export():
    return Response(crm.to_csv(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="crm.csv"'})


@router.post("/test-data")
def test_data():
    ids = crm.add_test_data(outreach.conf()["language"])
    for cid in ids:
        if crm.get(cid)["run"] == 0:
            outreach.begin(cid)
    return {"ids": ids}


KEEP = ("name", "industry", "address", "location_type", "employees", "canteen", "signals", "decision_maker", "website", "about", "score", "rank", "open_jobs", "reliability")


def _ranked(search_id: UUID, ranks: list[int]) -> tuple[dict, list[dict]]:
    search = store.get_search(str(search_id))
    chosen = [c for c in store.get_companies(str(search_id)) if c["rank"] in ranks] if search else []
    if not chosen:
        raise HTTPException(404, "These companies were not found. Open the search on the map first.")
    if search["status"] != "done":  # ranks can still change, so rank 3 could become another company
        raise HTTPException(409, "The ranking is not finished yet.")
    return search, chosen


def _record(c: dict, city: str) -> dict:
    return {**{k: c.get(k) for k in KEEP}, "city": city, "contacts": website.contact_data(c["website"])}


class Import(BaseModel):
    search_id: UUID
    ranks: list[int] = Field(min_length=1, max_length=10)


@router.post("/import")
def import_companies(req: Import):
    """Takes companies from a finished map search. Their data is copied; nobody is contacted."""
    search, chosen = _ranked(req.search_id, req.ranks)
    ids = []
    for c, data in zip(chosen, workers.map(lambda c: _record(c, search["city"]), chosen)):
        cid = crm.add(data, f"the {search['city']} list, rank {c['rank']}", language=outreach.conf()["language"])
        if crm.get(cid)["run"] == 0:
            outreach.begin(cid)
        ids.append(cid)
    return {"ids": ids}


@router.get("/map/{search_id}/{rank}")
def on_the_map(search_id: UUID, rank: int):
    """Outreach for one company on the map. Only looking does not add it to the CRM: then the id is null."""
    search, (c, *_) = _ranked(search_id, [rank])
    row = crm.find(c["name"], search["city"])
    if not row:
        row = {"id": None, "name": c["name"], "is_test": False, "source": "", "language": outreach.conf()["language"], "consent": [], "channels": [], "stage": "channels",
               "status": "New", "next_step": "Choose the channels", "next_step_date": "", "call_summary": "", "objections": "", "error": "", "updated_at": None,
               "data": _record(c, search["city"])}
    return {**_view(row), "search_id": str(search_id), "rank": rank}


@router.get("/calls/{call_id}/recording")
def recording(call_id: UUID):
    c = crm.call(str(call_id))
    if not c or not c["recording"] or not (RECORDINGS / c["recording"]).is_file():
        raise HTTPException(404, "There is no recording for this call.")
    return FileResponse(RECORDINGS / c["recording"], media_type="audio/webm")


@router.post("/calls/{call_id}/recording")
async def save_recording(call_id: UUID, request: Request):
    c = crm.call(str(call_id))
    if not c:
        raise HTTPException(404, "This call does not exist.")
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > 60_000_000:
            raise HTTPException(413, "The recording is too large.")
    if len(body) < 1000:
        raise HTTPException(422, "The recording is empty.")
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    name = f"{call_id}.webm"
    (RECORDINGS / name).write_bytes(body)
    crm.set_recording(str(call_id), name)
    return {"ok": True}


def _view(row: dict) -> dict:
    sid, d, c = str(row["id"]) if row["id"] else None, row["data"], outreach.conf()
    return {**{k: row[k] for k in ("name", "is_test", "source", "language", "consent", "channels", "stage", "status", "next_step", "next_step_date",
                                   "call_summary", "objections", "error", "data")}, "id": sid,
            "persona": c["personas"][outreach.persona_of(d, c["personas"])]["label"], "updated_at": row["updated_at"],
            "options": outreach.suggest_channels(d, row["consent"]), "steps": crm.steps(sid) if sid else [],
            "calls": [{**x, "recording": bool(x["recording"])} for x in crm.calls(sid)] if sid else [], "log": crm.log_of(sid) if sid else []}


@router.get("/{cid}")
def detail(cid: UUID):
    return _view(_get(cid))


class Choice(BaseModel):
    channels: list[ChannelId] = Field(min_length=1, max_length=5)
    language: Literal["de", "en"] = "de"


@router.post("/{cid}/channels")
def choose_channels(cid: UUID, req: Choice):
    row = _get(cid)
    sid = str(cid)
    if row["stage"] != "channels" or not outreach.paused_at(sid, "channels"):
        raise HTTPException(409, "The channels are already chosen. Use “Choose channels again”.")
    possible = {o["id"] for o in outreach.suggest_channels(row["data"], row["consent"]) if o["possible"]}
    if not set(req.channels) <= possible:
        raise HTTPException(422, "One of these channels is not possible for this company.")
    crm.update(sid, channels=req.channels, language=req.language, stage="writing", next_step="Drafts are being written")
    crm.note(sid, "You", "Chose: " + ", ".join(outreach.LABELS[c] for c in req.channels))
    workers.submit(outreach.resume, sid, {"channels": req.channels})
    return {"ok": True}


class Decision(BaseModel):
    action: Literal["approve", "reject", "rewrite"]
    subject: str = Field("", max_length=300)
    body: str | None = Field(None, max_length=5000)
    note: str = Field("", max_length=400)


class Review(BaseModel):
    decisions: dict[str, Decision]


@router.post("/{cid}/review")
def review(cid: UUID, req: Review):
    sid = str(cid)
    if _get(cid)["stage"] != "approval" or not outreach.paused_at(sid, "approval"):
        raise HTTPException(409, "There is nothing to approve right now.")
    open_steps = {s["step"] for s in crm.steps(sid) if s["status"] == "draft"}
    if set(req.decisions) != open_steps:
        raise HTTPException(422, "Decide on every open draft first.")
    crm.update(sid, stage="writing")
    workers.submit(outreach.resume, sid, {"decisions": {k: v.model_dump() for k, v in req.decisions.items()}})
    return {"ok": True}


@router.post("/{cid}/restart")
def restart(cid: UUID):
    if _get(cid)["stage"] == "writing":
        raise HTTPException(409, "The drafts are being written. Wait a moment.")
    outreach.begin(str(cid))
    crm.note(str(cid), "You", "Started again with the channels")
    return {"ok": True}


class Edit(BaseModel):
    status: str | None = None
    next_step: str | None = Field(None, max_length=200)
    next_step_date: str | None = Field(None, max_length=40)
    call_summary: str | None = Field(None, max_length=1000)


@router.patch("/{cid}")
def edit(cid: UUID, req: Edit):
    _get(cid)
    fields = req.model_dump(exclude_none=True)
    if fields.get("status") not in (None, *crm.STATUSES):
        raise HTTPException(422, "This status does not exist.")
    if fields:
        crm.update(str(cid), **fields)
        crm.note(str(cid), "You", "Changed: " + ", ".join(k.replace("_", " ") for k in fields))
    return {"ok": True}


@router.delete("/{cid}")
def delete(cid: UUID):
    _get(cid)
    for c in crm.calls(str(cid)):
        if re.fullmatch(r"[0-9a-f-]{36}\.webm", c["recording"]):
            (RECORDINGS / c["recording"]).unlink(missing_ok=True)
    crm.remove(str(cid))
    return {"ok": True}


@router.websocket("/{cid}/call")
async def voice_call(ws: WebSocket, cid: UUID, language: Literal["de", "en"] = "en", voice: bool = True):
    # Other websites must not be able to open a call through the browser.
    if urlsplit(ws.headers.get("origin", "")).netloc != ws.headers.get("host"):
        await ws.close(code=4403)
        return
    row = crm.get(str(cid))
    if not row:
        await ws.close(code=4404)
        return
    await ws.accept()
    await call.handle(ws, row, language, voice)
