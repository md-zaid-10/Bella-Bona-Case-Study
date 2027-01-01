"""Records what every workflow step is doing, so the page can show it live."""
import functools
import time

from . import store

# (id, label). Ids with a dot are parallel parts of the step before the dot.
STEPS = [
    ("discover", "Search the sources"), ("discover.osm", "OpenStreetMap"), ("discover.wikidata", "Wikidata"), ("discover.jobs", "Job ads"),
    ("prerank", "Merge and first ranking"), ("widen", "Widen the search area"), ("research", "Read websites and job texts"),
    ("score", "Check the register and score"), ("recheck", "Recheck every fact"), ("preview", "Show the map"),
    ("rerank", "AI ranking"), ("ground", "Check the AI texts"), ("save", "Save to Postgres"),
]


def start(search_id: str, step: str, text: str = "") -> float:
    store.add_event(search_id, step, "start", text)
    return time.time()


def note(search_id: str, step: str, text: str, kind: str = "info") -> None:
    store.add_event(search_id, step, kind, text)


def done(search_id: str, step: str, started: float, text: str, kind: str = "done") -> None:
    store.add_event(search_id, step, kind, text, round(time.time() - started, 1))


def tracked(node):
    """Wraps a LangGraph node: logs start, end, duration and the summary the node returns as '_summary'."""
    @functools.wraps(node)
    def run(state):
        sid, t0 = state["search_id"], start(state["search_id"], node.__name__)
        try:
            out = dict(node(state) or {})
        except Exception as e:
            done(sid, node.__name__, t0, str(e)[:300], "fail")
            raise
        done(sid, node.__name__, t0, out.pop("_summary", ""))
        return out
    return run


def overview(search_id: str, live: bool = False) -> list[dict]:
    """One entry per step with status, time and log lines, for the page."""
    steps = {sid: {"id": sid, "label": label, "status": "waiting", "seconds": 0, "summary": "", "log": []} for sid, label in STEPS}
    began = {}
    for e in store.get_events(search_id):
        s = steps.get(e["step"])
        if not s:
            continue
        if e["kind"] == "start":
            s["status"], began[s["id"]] = "running", e["at"]
            if e["text"]:
                s["summary"] = e["text"]
        elif e["kind"] in ("done", "fail"):
            s["status"] = "done" if e["kind"] == "done" else "failed"
            s["seconds"] = round(s["seconds"] + (e["seconds"] or 0), 1)  # repeated steps add up
            s["summary"] = e["text"] or s["summary"]
        else:
            s["log"].append({"kind": e["kind"], "text": e["text"], "at": e["at"].astimezone().strftime("%H:%M:%S")})
            if s["status"] == "running":
                s["summary"] = e["text"]
    for s in steps.values():
        if live and s["status"] == "running":  # keep the clock running
            s["seconds"] = round(s["seconds"] + time.time() - began[s["id"]].timestamp(), 1)
    out = []
    for s in steps.values():
        s["log"] = s["log"][-60:]
        if "." in s["id"]:
            next(x for x in out if x["id"] == s["id"].split(".")[0]).setdefault("parts", []).append(s)
        elif not (s["id"] == "widen" and s["status"] == "waiting"):  # only shown when it was needed
            out.append(s)
    return out
