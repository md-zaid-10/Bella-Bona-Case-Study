import logging
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
from fastapi import FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ads, ads_api, cache, crm, crm_api, gate, graph, leads, sources, steps, store
from .config import ROOT, cfg
from .net import client

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
workers = ThreadPoolExecutor(2)


@asynccontextmanager
async def lifespan(_):
    store.init()
    crm.init()
    ads.init()
    leads.init()
    graph.setup_checkpoints()
    leads.watch()
    yield
    leads.stop()
    workers.shutdown(wait=False, cancel_futures=True)
    crm_api.workers.shutdown(wait=False, cancel_futures=True)
    ads_api.workers.shutdown(wait=False, cancel_futures=True)
    store.pool.close()


app = FastAPI(title="Lead engine", lifespan=lifespan)
app.add_middleware(gate.Gate)
app.include_router(crm_api.router)
app.include_router(ads_api.router)
app.include_router(leads.router)


class Place(BaseModel):
    name: str = Field(max_length=100)
    osm: str = Field(max_length=40)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    label: str = Field("", max_length=300)
    state: str = Field("", max_length=100)


class SearchRequest(BaseModel):
    place: Place
    refresh: bool = False


@app.get("/api/places")
def places(q: str):
    if not 2 <= len(q.strip()) <= 80:
        raise HTTPException(422, "Enter a city name.")
    try:
        found = sources.find_places(q.strip())
    except httpx.HTTPError:
        raise HTTPException(502, "The city search did not answer. Check your internet connection and try again.")
    if not found:
        raise HTTPException(404, f"No city called “{q.strip()}” was found.")
    # Clear winner: use it. Otherwise the page asks which one is meant.
    clear = len(found) == 1 or found[0]["importance"] - found[1]["importance"] > 0.1
    return {"places": found[:1] if clear else found[:5]}


@app.post("/api/searches")
def start(req: SearchRequest):
    place = req.place.model_dump()
    old = store.find_recent(place["osm"], 0 if req.refresh else cfg()["reuse_days"])
    if old:
        return {"id": old, "reused": True}
    sid = store.create_search(place)
    workers.submit(graph.run, sid, place)
    return {"id": sid, "reused": False}


def _search(sid: UUID) -> dict:
    row = store.get_search(str(sid))
    if not row:
        raise HTTPException(404, "This search does not exist.")
    return row


@app.post("/api/searches/{sid}/resume")
def resume(sid: UUID):
    row = _search(sid)
    if row["status"] == "failed":
        store.update(str(sid), status="running", error="", message="Continuing from the last saved step")
        workers.submit(graph.run, str(sid), row["place"])
    return {"id": str(sid)}


@app.get("/api/searches/{sid}")
def status(sid: UUID, companies: bool = True):
    row = _search(sid)
    out = {k: row[k] for k in ("city", "place", "status", "message", "progress", "error", "stats")}
    out["workflow"] = steps.overview(str(sid), live=row["status"] == "running")
    out["companies"] = store.get_companies(str(sid)) if companies and (row["status"] == "done" or row["stats"].get("preview")) else []
    return out


@app.get("/api/searches/{sid}/companies.csv")
def download(sid: UUID):
    city = re.sub(r"[^A-Za-z0-9]+", "-", _search(sid)["city"]).strip("-").lower() or "city"
    return Response(store.to_csv(store.get_companies(str(sid))), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="top-companies-{city}.csv"'})


@app.get("/api/recent")
def recent():
    return store.recent()


@app.get("/api/cache")
def cache_stats():
    return cache.stats()


@app.get("/tiles/{z}/{x}/{y}.png")
def tile(z: int, x: int, y: int):
    """OpenStreetMap tiles, kept in Redis. Only tiles someone looks at are fetched."""
    if not (0 <= z <= 19 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(404)
    k = f"tile:{z}/{x}/{y}"
    png, state = cache.get(k), "HIT"
    if png is None:
        state = "MISS"
        try:
            with client(15) as c:
                resp = c.get(cfg()["sources"]["tiles"].format(z=z, x=x, y=y))
                resp.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(502, "Map tile not available")
        png = resp.content
        cache.put(k, png, "tiles")
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=86400", "X-Cache": state})


class Pages(StaticFiles):
    """The browser asks each time whether a page or style has changed, so an update shows at once."""
    def file_response(self, *args, **kw):
        r = super().file_response(*args, **kw)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/", Pages(directory=ROOT / "static", html=True))
