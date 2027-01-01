"""Web API of the Ads page (Build 3)."""
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import ads, llm, outreach, store

router = APIRouter(prefix="/api/ads")
workers = ThreadPoolExecutor(1)  # one round at a time: the browser and ffmpeg need the computer


def _run(rid: UUID) -> dict:
    row = ads.run(str(rid))
    if not row:
        raise HTTPException(404, "This round does not exist.")
    return row


@router.get("")
def overview():
    c = ads.conf()
    return {"ai": bool(llm.enabled()), "count": c["options"], "batch": sum(c["batch"].values()), "formats": c["formats"],
            "angles": [{"id": k, "label": a["label"], "kind": a["kind"]} for k, a in c["angles"].items()],
            "personas": [{"id": k, "label": p["label"]} for k, p in outreach.conf()["personas"].items()],
            "runs": [{**r, "id": str(r["id"]), "city": ads._city(r["brief"]), "images": r["ads"] - r["videos"]} for r in ads.runs()]}


class Brief(BaseModel):
    idea: str = Field("", max_length=600)
    persona: str = Field("", max_length=40)
    angle: str = Field("", max_length=40)
    media: Literal["image", "video", "both"] = "both"
    n: int = Field(4, ge=1, le=5)
    hook: str = Field("", max_length=120)
    winners: bool = False
    search_id: UUID | None = None  # ads for the companies on this map
    rank: int | None = Field(None, ge=1)  # ads for companies like this one
    city: str = Field("", max_length=100)


def _brief(b: Brief) -> dict:
    d = {k: v.strip() if isinstance(v, str) else v for k, v in b.model_dump().items()}
    if d["persona"] and d["persona"] not in outreach.conf()["personas"] or d["angle"] and d["angle"] not in ads.conf()["angles"]:
        raise HTTPException(422, "This persona or angle does not exist.")
    if d["idea"] and not llm.enabled():
        raise HTTPException(422, "An own idea needs the AI. Add GEMINI_API_KEY to the .env file, or leave the idea empty.")
    if d["idea"] and d["angle"]:
        d["hook"] = d["hook"] or d["idea"][:120]  # both given: the angle sets the picture, the idea sets the hook
        d["idea"] = ""
    if d["winners"] and not ads.scores():
        raise HTTPException(422, "Winners are built from the 12 angles, and none of them has results yet. Add results for one of those ads first.")
    sid, rank = d.pop("search_id"), d.pop("rank")
    d |= {"segments": [], "rank": None, "basis": "", "city": d["city"] or ads.conf()["home_city"]}
    if sid and not d["idea"] and not d["winners"]:
        d |= _from_map(str(sid), rank)
        if d["angle"]:  # the user changed the suggested angle: the user wins
            d["segments"] = [s for s in d["segments"] if s["angle"] == d["angle"]]
    _open_city(d["city"])
    if d["angle"] and d["angle"] not in ads.angles_for(d["city"]):
        raise HTTPException(422, f"This angle is a local joke and does not work in {d['city']}.")
    return d


def _search(sid: str) -> dict:
    s = store.get_search(sid)
    if not s or s["status"] != "done":
        raise HTTPException(404, "This map search was not found or is not finished.")
    return _open_city(s["city"]) and s


def _open_city(city: str) -> bool:
    if city in outreach.conf()["served"]:  # "opening soon" would be wrong there
        raise HTTPException(422, f"Bella&Bona already delivers in {city}, so these launch ads do not fit.")
    return True


def _company(sid: str, rank: int) -> dict:
    c = next((c for c in store.get_companies(sid) if c["rank"] == rank), None)
    if not c:
        raise HTTPException(404, "This company is not on the map.")
    return c


def _from_map(sid: str, rank: int | None) -> dict:
    """Turns map data into target groups. The company's name is kept for the page only: the writer never gets it."""
    s = _search(sid)
    if rank:
        c = _company(sid, rank)
        return {"rank": rank, "city": s["city"], "basis": f"companies like {c['name']}", "segments": [{**x, "why": f"for companies that {x['because']}"} for x in ads.segments_of(c, s["city"])[:3]]}
    return {"city": s["city"], "basis": f"the {s['city']} map", "segments": [{**x, "why": f"{x['count']} of {x['total']} companies on the map {x['because']}"} for x in ads.ideas(sid, s["city"])]}


class NewRun(Brief):
    kind: Literal["options", "batch", "starter"] = "options"


@router.post("")
def start(req: NewRun):
    c = ads.conf()
    if req.kind == "starter":  # the first visit: four ads with the hand-written texts, without using the AI
        if old := ads.runs():
            return {"id": str(old[0]["id"])}
        brief = {**Brief().model_dump(), "examples": True}
    else:
        brief = _brief(req)
    rid = ads.create({**brief, "kind": req.kind, "n": sum(c["batch"].values()) if req.kind == "batch" else min(brief["n"], c["options"]["max"])})
    workers.submit(ads.go, rid)
    return {"id": rid}


@router.get("/ideas")
def map_ideas(search_id: UUID | None = None):
    """What a map suggests: the one that is open, otherwise the newest one of a city without deliveries yet."""
    angles, people, served = ads.conf()["angles"], outreach.conf()["personas"], outreach.conf()["served"]
    maps = [m for m in store.recent(30) if m["city"] not in served]
    mine = store.get_search(str(search_id)) if search_id else None
    m = {"id": str(search_id), "city": mine["city"]} if mine and mine["status"] == "done" and mine["city"] not in served else next(iter(maps), None)
    home = ads.conf()["home_city"]
    return {"city": m["city"] if m else home, "search_id": m and m["id"], "cities": list(dict.fromkeys([home, *(x["city"] for x in maps)])),
            "ideas": [{**x, "label": angles[x["angle"]]["label"], "persona_label": people[x["persona"]]["label"]} for x in ads.ideas(m["id"], m["city"])] if m else []}


@router.get("/fit/{search_id}/{rank}")
def fit(search_id: UUID, rank: int):
    """Which ads fit one company on the map: its situations, and finished ads for them (chosen ones first)."""
    city = _search(str(search_id))["city"]
    c = _company(str(search_id), rank)
    segs, angles, people = ads.segments_of(c, city)[:3], ads.conf()["angles"], outreach.conf()["personas"]
    names = [s["angle"] for s in segs]
    found = ads._q("SELECT * FROM ads WHERE status='ready' AND city=%s AND angle = ANY(%s) ORDER BY chosen DESC, array_position(%s::text[], angle), n DESC", city, names, names)
    best = list({a["angle"]: a for a in reversed(found)}.values())
    best.sort(key=lambda a: (not a["chosen"], names.index(a["angle"])))
    return {"company": c["name"], "city": city, "segments": [{**s, "label": angles[s["angle"]]["label"], "persona_label": people[s["persona"]]["label"]} for s in segs], "ads": [_show(a) for a in best[:3]]}


@router.get("/results")
def results():
    return ads.results()


class Simulate(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=60)


@router.post("/results/simulate")
def simulate(req: Simulate):
    ids = [str(i) for i in req.ids if (a := ads.ad(str(i))) and a["status"] == "ready"]
    if not ids:
        raise HTTPException(404, "These ads do not exist.")
    ads.simulate(ids, int(time.time()))
    return ads.results()


@router.delete("/results/simulated")
def clear_simulated():
    ads.clear_simulated()
    return ads.results()


class Result(BaseModel):
    views: int = Field(ge=1, le=50_000_000)
    clicks: int = Field(ge=0)
    leads: int = Field(ge=0)


@router.put("/{aid}/result")
def save_result(aid: UUID, req: Result):
    if not ads.ad(str(aid)):
        raise HTTPException(404, "This ad does not exist.")
    if not req.leads <= req.clicks <= req.views:
        raise HTTPException(422, "Leads cannot be higher than clicks, and clicks cannot be higher than views.")
    ads.save_result(str(aid), req.views, req.clicks, req.leads, False)
    return ads.results()


@router.get("/chosen")
def chosen():
    return {"ads": [_show(a) for a in ads._q("SELECT * FROM ads WHERE chosen AND status='ready' ORDER BY n DESC")]}


def _show(a: dict) -> dict:
    c = ads.conf()
    x = c["angles"].get(a["angle"], {})
    return {**{k: a[k] for k in ("n", "round", "angle", "template", "format", "why", "copy", "checks", "version", "status", "chosen", "writer", "city")}, "id": str(a["id"]), "run_id": str(a["run_id"]),
            "angle_label": x.get("label", "Own idea"), "kind": x.get("kind", "own idea"), "persona": outreach.conf()["personas"][a["persona"]]["label"], "format_label": c["formats"][a["format"]],
            "rows_rule": c["angles"][a["template"]]["rows"]["n"], "files": a["files"]}


@router.get("/runs/{rid}")
def detail(rid: UUID):
    r = _run(rid)
    return {**{k: r[k] for k in ("n", "kind", "brief", "stage", "error", "folder", "created_at")}, "id": str(rid), "ads": [_show(a) for a in ads.ads_of(str(rid))]}


def _answer(rid: UUID, answer: dict, stage: str) -> dict:
    if _run(rid)["stage"] != "choose" or not ads.waiting(str(rid)):
        raise HTTPException(409, "This round is still working. Wait a moment.")
    ads.set_run(str(rid), stage=stage)
    workers.submit(ads.go, str(rid), answer)
    return {"ok": True}


class Keep(BaseModel):
    ids: list[UUID] = Field(max_length=60)


@router.post("/runs/{rid}/keep")
def keep(rid: UUID, req: Keep):
    """The person's choice. Blocked ads cannot be chosen."""
    ready = {str(a["id"]) for a in ads.ads_of(str(rid)) if a["status"] == "ready"}
    ids = [str(i) for i in req.ids]
    if not set(ids) <= ready:
        raise HTTPException(422, "One of these ads is not finished or did not pass the check.")
    return _answer(rid, {"action": "keep", "ids": ids}, "saving")


@router.post("/runs/{rid}/more")
def more(rid: UUID, req: Brief):
    return _answer(rid, {"action": "more", "brief": {**_brief(req), "kind": "options", "examples": False}}, "planning")


class Redo(BaseModel):
    note: str = Field("", max_length=300)


class Edit(BaseModel):
    headline: str = Field(max_length=200)
    sub: str = Field(max_length=300)
    cta: str = Field(max_length=100)
    caption: str = Field(max_length=900)
    voice: str = Field("", max_length=700)
    slides: list[str] = Field([], max_length=3)
    rows: list[tuple[str, str]] = Field([], max_length=8)


def _mine(rid: UUID, aid: UUID) -> dict:
    a = ads.ad(str(aid))
    if not a or str(a["run_id"]) != str(rid):
        raise HTTPException(404, "This ad does not exist.")
    return a


@router.post("/runs/{rid}/ads/{aid}/redo")
def redo(rid: UUID, aid: UUID, req: Redo):
    _mine(rid, aid)
    if not llm.enabled():
        raise HTTPException(422, "Writing a new version needs the AI. You can still edit the text yourself.")
    return _answer(rid, {"action": "redo", "id": str(aid), "note": req.note.strip()}, "writing")


@router.post("/runs/{rid}/ads/{aid}/edit")
def edit(rid: UUID, aid: UUID, req: Edit):
    _mine(rid, aid)
    return _answer(rid, {"action": "edit", "id": str(aid), "copy": req.model_dump()}, "checking")


@router.post("/runs/{rid}/resume")
def resume(rid: UUID):
    if _run(rid)["stage"] != "failed":
        raise HTTPException(409, "This round did not stop.")
    ads.set_run(str(rid), stage="planning", error="")
    workers.submit(ads.go, str(rid), None, True)
    return {"ok": True}


@router.get("/file/{aid}/{name}")
def file(aid: UUID, name: str, download: bool = False):
    a = ads.ad(str(aid))
    path = ads.OUT / ads.run(str(a["run_id"]))["folder"] / name if a and name in a["files"] else None
    if not path or not path.is_file():
        raise HTTPException(404, "This file does not exist.")
    return FileResponse(path, filename=name if download else None)
