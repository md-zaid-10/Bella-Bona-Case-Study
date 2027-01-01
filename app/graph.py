"""The LangGraph workflow. State is saved to Postgres after every step,
so a stopped search continues where it left off (thread_id = search id).

discover -> prerank -> research (repeats) -> score -> recheck -> preview -> rerank -> ground -> save
    ^          |
    +- widen <-+  (too few companies: search a larger radius)
"""
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import TypedDict

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph

from . import jobs, llm, recheck as checker, register, scoring, sources, steps, store
from .config import cfg
from .website import read_website

log = logging.getLogger("graph")


class State(TypedDict, total=False):
    search_id: str
    place: dict
    radius_km: float
    candidates: list[dict]   # everything found, best first
    cursor: int              # how many candidates have been researched
    batches: int
    researched: list[dict]   # candidates with website facts and a confirmed location
    stats: dict


def _report(state: State, message: str, progress: float) -> None:
    store.update(state["search_id"], message=message, progress=progress)


def _add_time(stats: dict, step: str, started: float) -> None:
    seconds = dict(stats.get("seconds") or {})
    seconds[step] = round(seconds.get(step, 0) + time.time() - started, 1)
    stats["seconds"] = seconds


def discover(state: State) -> State:
    """OpenStreetMap, Wikidata and the federal job board are asked at the same time."""
    t0, sid = time.time(), state["search_id"]
    place, radius = state["place"], state.get("radius_km") or cfg()["radius_km"]
    _report(state, f"Searching OpenStreetMap, Wikidata and job ads within {radius:g} km", 0.05)
    stats, warnings = dict(state.get("stats") or {}), []

    def ask(part, load, problem):
        started = steps.start(sid, f"discover.{part}", "Asking …")
        try:
            found = load(place, radius)
        except Exception as e:
            steps.done(sid, f"discover.{part}", started, "No answer", "fail")
            if problem is None:
                raise
            log.warning("%s failed: %s", part, e)
            warnings.append(problem + " Run the search again later.")
            return []
        steps.done(sid, f"discover.{part}", started, f"{len(found):,} found")
        return found

    with ThreadPoolExecutor(3) as ex:
        osm = ex.submit(ask, "osm", sources.osm_companies, None)
        wiki = ex.submit(ask, "wikidata", sources.wikidata_companies, "Wikidata did not answer, so large employers may be missing.")
        ads = ex.submit(ask, "jobs", jobs.job_companies, "The job board did not answer, so hiring signals are missing.")
        osm, wiki, ads = osm.result(), wiki.result(), ads.result()
    merged = scoring.merge(osm, wiki, ads, cfg(), place)
    stats.update(found_osm=len(osm), found_wikidata=len(wiki), found_jobs=len(ads), candidates=len(merged), radius_km=radius,
                 warning=" ".join(warnings))
    _add_time(stats, "search", t0)
    return {"candidates": merged, "radius_km": radius, "stats": stats, "cursor": 0, "batches": 0, "researched": [],
            "_summary": f"{len(osm) + len(wiki) + len(ads):,} entries found, {len(merged):,} suitable companies after merging and filtering"}


def prerank(state: State) -> State:
    conf, ranked = cfg(), state["candidates"]
    _report(state, f"Ranking {len(ranked)} companies", 0.2)
    for co in ranked:
        co["first_score"] = scoring.first_score(co, conf)
    ranked.sort(key=lambda c: (-c["first_score"], c["name"]))
    ranked = ranked[:conf["batch_size"] * conf["max_batches"]]
    return {"candidates": ranked, "_summary": f"Best so far: {', '.join(c['name'] for c in ranked[:3])}"}


def enough_candidates(state: State) -> str:
    conf = cfg()
    if len(state["candidates"]) < conf["pool_size"] and state["radius_km"] < conf["max_radius_km"]:
        return "widen"
    return "research"


def widen(state: State) -> State:
    radius = min(state["radius_km"] * 1.5, cfg()["max_radius_km"])
    return {"radius_km": radius, "_summary": f"Only {len(state['candidates'])} companies, so searching again within {radius:g} km"}


def _locate(co: dict, facts: dict, place: dict, radius: float) -> bool:
    """Every company on the map needs a real position. Returns False if none is found."""
    if co["lat"] is not None:
        return True
    for address in facts["addresses"]:
        hit = sources.locate(address, place, radius)
        if hit and hit["has_street"]:
            co.update(lat=hit["lat"], lon=hit["lon"], address=address, location_type="registered address")
            return True
    hit = sources.locate(co["name"], place, radius)
    if hit and hit["kind"].split("/")[0] in ("office", "man_made", "landuse", "building", "industrial"):
        co.update(lat=hit["lat"], lon=hit["lon"], address=hit["address"], location_type="found by name")
        return True
    if co.get("area"):  # a job ad without a street: only the postcode area is known
        co.update(lat=co["area"]["lat"], lon=co["area"]["lon"], address=co["area"]["town"], location_type="approximate area")
        return True
    return False


def _investigate(co: dict) -> tuple[dict, str]:
    """Reads the job ads first: they can reveal the website. Then the website."""
    pages, website = {}, co["website"]
    for i, ad in enumerate(co["job_ads"][:2]):
        try:
            text = jobs.job_text(ad["ref"])
        except Exception:
            continue
        pages[f"job{i}"] = {"url": jobs.job_url(ad["ref"]), "text": text}
        website = website or jobs.website_from_text(co["name"], text)
    return read_website(website, pages), website


def _headcount(co: dict, facts: dict) -> None:
    """The company's own number wins over Wikidata, which is often older. If they differ strongly, the smaller
    one is often a single department or an old figure: use the larger one and show the disagreement."""
    own, wiki = facts["employees"], co["employees"]
    co["employees_wikidata"] = wiki
    if not own:
        return
    if wiki and max(own["value"], wiki) > 3 * min(own["value"], wiki):
        co["headcount_conflict"] = f"Sources disagree on headcount: {own['value']:,} (company) and {wiki:,} (Wikidata)"
        if wiki > own["value"]:
            return
    co["employees"] = own["value"]
    co["employees_source"] = "job ad" if "arbeitsagentur.de" in own["url"] else "company website"
    co["employees_evidence"] = own


def _combine(co: dict, twin: dict) -> None:
    for f in ("open_jobs", "job_ads", "job_signal", "legal_name", "employees", "employees_source", "decision_maker", "canteen_found"):
        co[f] = co.get(f) or twin.get(f)
    co["sources"] += [u for u in twin["sources"] if u not in co["sources"]]
    co["source_names"] += [n for n in twin["source_names"] if n not in co["source_names"]]
    known = {s["type"] for s in co["signals"]}
    co["signals"] += [s for s in twin["signals"] if s["type"] not in known]


def research(state: State) -> State:
    """Websites are read in parallel. Address lookups are limited to one per second,
    so they run while the remaining websites are still loading."""
    t0, sid = time.time(), state["search_id"]
    conf, place = cfg(), state["place"]
    cursor = state["cursor"]
    done, pool = list(state["researched"]), conf["pool_size"]
    # Some companies drop out (too small, no location), so read a few more than are still needed.
    size = min(conf["batch_size"], math.ceil((pool - len(done)) * 1.3) + 3)
    batch = state["candidates"][cursor:cursor + size]
    _report(state, f"Reading websites: {len(done)} of {pool} companies checked", 0.25 + 0.45 * min(1, len(done) / pool))
    steps.note(sid, "research", f"Round {state['batches'] + 1}: {len(batch)} companies, {conf['website_threads']} at the same time")
    stats = dict(state["stats"])
    ex = ThreadPoolExecutor(conf["website_threads"])
    tasks = {ex.submit(_investigate, co): co for co in batch}
    for n, task in enumerate(as_completed(tasks), 1):
        co, (facts, website) = tasks[task], task.result()
        if website and not co["website"]:
            co["website"], co["domain"] = website, sources.domain_of(website)
            steps.note(sid, "research", f"{co['name']}: found the website in a job ad")
        if n % 5 == 0:
            _report(state, f"Reading websites: {cursor + n} companies checked", 0.25 + 0.45 * min(1, (len(state["researched"]) + n) / pool))
        if n % 10 == 0:
            steps.note(sid, "research", f"{cursor + n} companies read, last: {co['name']}")
        _headcount(co, facts)
        if co["employees"] and co["employees"] < conf["min_employees"]:
            stats["too_small"] = stats.get("too_small", 0) + 1
            steps.note(sid, "research", f"{co['name']}: left out, only {co['employees']} employees")
            continue
        if not _locate(co, facts, place, state["radius_km"]):
            stats["no_location"] = stats.get("no_location", 0) + 1
            steps.note(sid, "research", f"{co['name']}: left out, no address found in the area")
            continue
        co.update(signals=facts["signals"], canteen_found=facts["canteen"], decision_maker=facts["decision_maker"],
                  about=facts["about"], website_error=facts["error"], website_read=facts["read"])
        scoring.refine_industry(co, conf)
        if facts["error"]:
            stats["website_unread"] = stats.get("website_unread", 0) + 1
        if not co["address"] and facts["addresses"]:
            co["address"] = facts["addresses"][0]
        twin = next((d for d in done if co["domain"] and co["domain"] == d["domain"]), None)
        if twin:  # a job ad revealed the website of a company that is already in the list
            _combine(twin, co)
            continue
        done.append(co)
    ex.shutdown()
    _add_time(stats, "websites", t0)
    return {"researched": done, "cursor": cursor + len(batch), "batches": state["batches"] + 1, "stats": stats,
            "_summary": f"{len(done)} companies researched, {stats.get('website_unread', 0)} websites could not be read"}


def more_research(state: State) -> str:
    conf = cfg()
    if (len(state["researched"]) >= conf["pool_size"] or state["cursor"] >= len(state["candidates"])
            or state["batches"] >= conf["max_batches"]):
        return "score"
    return "research"


def _top(companies: list[dict], conf: dict) -> list[dict]:
    """The best companies by final score, with their rank and tier set."""
    for co in companies:
        weight = conf["ai_weight"] if co["ai_fit"] is not None else 0
        co["ai_weight"] = weight
        co["score"] = round(co["rule_score"] * (1 - weight) + (co["ai_fit"] or 0) * weight, 1)
        if co["ai_fit"] is None and co.get("ai_limit") is not None:  # a rejected AI text must not lift a company above its AI score
            co["score"] = min(co["score"], round(co["rule_score"] * (1 - conf["ai_weight"]) + co["ai_limit"] * conf["ai_weight"], 1))
        co["tier"] = scoring.tier(co["score"])
    top = sorted(companies, key=lambda c: (-c["score"], -c["first_score"], c["name"]))[:conf["top_n"]]
    # The first rank is counted within this list, so the change shown is meaningful.
    for i, co in enumerate(sorted(top, key=lambda c: (-c["first_score"], c["name"])), 1):
        co["first_rank"] = i
    for i, co in enumerate(top, 1):
        co["rank"] = i
    return top


def score(state: State) -> State:
    """Rules score every company. The best ones are looked up in the official register."""
    conf, city, stats = cfg(), state["place"]["name"], dict(state["stats"])
    companies = state["researched"]
    _report(state, f"Scoring {len(companies)} researched companies", 0.72)
    for co in companies:
        scoring.full_score(co, conf)
    companies.sort(key=lambda c: (-c["rule_score"], -c["first_score"]))
    likely = companies[:register.PER_MINUTE]
    stats["registered"] = register.verify(likely, city)
    closed = [c for c in likely if (c.get("register") or {}).get("status") == "INACTIVE"]
    for co in closed:
        steps.note(state["search_id"], "score", f"{co['name']}: left out, inactive in the LEI register")
    companies = [c for c in companies if c not in closed]
    stats["researched"] = len(companies)
    return {"researched": companies, "stats": stats, "_summary": f"{stats['registered']} of {len(likely)} found in the LEI register"}


def recheck(state: State) -> State:
    """Every fact is compared with its source again before anything is shown."""
    conf, city, stats, sid = cfg(), state["place"]["name"], dict(state["stats"]), state["search_id"]
    _report(state, "Rechecking every fact against its source", 0.75)
    companies = state["researched"]
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda c: checker.check_facts(c, state["place"], state["radius_km"]), companies))
    checked = failed = 0
    kept = []
    for co in companies:
        checked += len(co["checks"])
        for c in co["checks"]:
            if not c["ok"]:
                failed += 1
                steps.note(sid, "recheck", f"{co['name']}: {c['text']}", "warn")
        small = co["employees"] and co["employees"] < conf["min_employees"]  # possible after a wrong number was removed
        if co["outside"] or small:
            continue
        scoring.full_score(co, conf)
        co["ai_fit"], co["ai_reason"], co["description_by"], co["ai_limit"] = None, "", "rules", None
        co["description"] = scoring.plain_description(co, city)
        kept.append(co)
    stats.update(facts_checked=checked, facts_removed=failed)
    return {"researched": kept, "stats": stats, "_summary": f"{checked} facts checked, {failed} removed"}


def preview(state: State) -> State:
    """The map already shows the rule ranking while the AI is working."""
    if state["researched"]:
        store.save_companies(state["search_id"], _top(state["researched"], cfg()))
        store.update(state["search_id"], stats={**state["stats"], "preview": True})
    return {"_summary": f"{min(len(state['researched']), cfg()['top_n'])} companies on the map, ranked by rules"}


def rerank(state: State) -> State:
    """The AI ranks the best companies with the full picture."""
    t0, conf, stats, sid = time.time(), cfg(), dict(state["stats"]), state["search_id"]
    companies = sorted(state["researched"], key=lambda c: (-c["rule_score"], -c["first_score"]))
    pool = companies[:max(conf["top_n"], conf["ai_pool"])]
    if conf["ai_weight"]:
        llm.rank(pool, stats, lambda done, total: _report(state, f"AI is ranking: {done} of {total} companies", 0.8 + 0.12 * done / total),
                 lambda text, kind="info": steps.note(sid, "rerank", text, kind))
    _add_time(stats, "ranking", t0)
    ranked = sum(c["ai_fit"] is not None for c in pool)
    return {"researched": pool, "stats": stats,
            "_summary": f"{ranked} of {len(pool)} companies ranked" if ranked else "Skipped: no API key" if not llm.enabled() else "The AI did not answer in time"}


def ground(state: State) -> State:
    """AI texts are only shown if the facts support them. Otherwise the AI judgement is dropped."""
    stats, sid, city = dict(state["stats"]), state["search_id"], state["place"]["name"]
    _report(state, "Checking the AI texts against the facts", 0.95)
    judged = [c for c in state["researched"] if c["ai_fit"] is not None]
    rejected = 0
    for co in judged:
        if not checker.check_ai(co, scoring.plain_description(co, city)):
            rejected += 1
            steps.note(sid, "ground", f"{co['name']}: {co['checks'][-1]['text']}", "warn")
    top = _top(state["researched"], cfg())
    stats.update(ai_ranked=sum(c["ai_fit"] is not None for c in top), ai_rejected=rejected)
    return {"researched": top, "stats": stats, "_summary": f"{len(judged)} AI texts checked, {rejected} rejected" if judged else "Nothing to check"}


def save(state: State) -> State:
    if not state["researched"]:
        raise RuntimeError("No matching companies found. Try a larger city or raise radius_km in config.yaml.")
    store.save_companies(state["search_id"], state["researched"])
    return {"_summary": f"{len(state['researched'])} companies saved"}


def build(checkpointer=None):
    g = StateGraph(State)
    for node in (discover, prerank, widen, research, score, recheck, preview, rerank, ground, save):
        g.add_node(node.__name__, steps.tracked(node))
    g.add_edge(START, "discover")
    g.add_edge("discover", "prerank")
    g.add_conditional_edges("prerank", enough_candidates, ["widen", "research"])
    g.add_edge("widen", "discover")
    g.add_conditional_edges("research", more_research, ["research", "score"])
    for a, b in (("score", "recheck"), ("recheck", "preview"), ("preview", "rerank"), ("rerank", "ground"), ("ground", "save"), ("save", END)):
        g.add_edge(a, b)
    return g.compile(checkpointer=checkpointer)


def setup_checkpoints() -> None:
    PostgresSaver(store.pool).setup()


def run(search_id: str, place: dict) -> None:
    """Start a search, or continue it from its last saved step."""
    app = build(PostgresSaver(store.pool))
    conf = {"configurable": {"thread_id": search_id}, "recursion_limit": 60}
    try:
        started = app.get_state(conf).values
        out = app.invoke(None if started else {"search_id": search_id, "place": place}, conf)
        if not store.get_companies(search_id):
            raise RuntimeError("This search was started with an older version. Please search again.")
        store.update(search_id, status="done", message="Finished", progress=1, error="", stats=out["stats"])
    except Exception as e:
        log.exception("Search %s failed", search_id)
        store.update(search_id, status="failed", error=str(e)[:500] or type(e).__name__)
