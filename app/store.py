"""Postgres: searches, their ranked companies, and the LangGraph checkpoints."""
import csv
import io
import uuid

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .config import DATABASE_URL

pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=10, open=False,
                      kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None})

SCHEMA = """
CREATE TABLE IF NOT EXISTS searches (
  id uuid PRIMARY KEY, city text NOT NULL, osm text NOT NULL, place jsonb NOT NULL,
  status text NOT NULL DEFAULT 'running',           -- running | done | failed
  message text NOT NULL DEFAULT '', progress real NOT NULL DEFAULT 0, error text NOT NULL DEFAULT '',
  stats jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz);
CREATE INDEX IF NOT EXISTS searches_osm ON searches (osm, created_at DESC);
CREATE TABLE IF NOT EXISTS companies (
  search_id uuid NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  rank int NOT NULL, first_rank int NOT NULL, name text NOT NULL, industry text NOT NULL, score real NOT NULL,
  employees int, lat double precision NOT NULL, lon double precision NOT NULL, website text NOT NULL DEFAULT '',
  description text NOT NULL, data jsonb NOT NULL, PRIMARY KEY (search_id, rank));
CREATE TABLE IF NOT EXISTS events (                 -- what each workflow step did, for the live view
  id bigserial PRIMARY KEY, search_id uuid NOT NULL REFERENCES searches(id) ON DELETE CASCADE,
  step text NOT NULL, kind text NOT NULL, text text NOT NULL DEFAULT '', seconds real, at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS events_search ON events (search_id, id);
"""


def init() -> None:
    pool.open(wait=True, timeout=20)
    with pool.connection() as c:
        c.execute(SCHEMA)
        # A run cannot survive an app restart, but its checkpoint does: offer to continue it.
        c.execute("UPDATE searches SET status='failed', error='The app was stopped during this search.' WHERE status='running'")


def create_search(place: dict) -> str:
    sid = str(uuid.uuid4())
    with pool.connection() as c:
        c.execute("INSERT INTO searches (id, city, osm, place, message) VALUES (%s,%s,%s,%s,'Starting')",
                  (sid, place["name"], place["osm"], Jsonb(place)))
    return sid


def update(sid: str, **fields) -> None:
    allowed = {"status", "message", "progress", "error", "stats"}
    assert set(fields) <= allowed
    sets = ", ".join(f"{k}=%s" for k in fields)
    if fields.get("status") == "done":
        sets += ", finished_at=now()"
    values = [Jsonb(v) if k == "stats" else v for k, v in fields.items()]
    with pool.connection() as c:
        c.execute(f"UPDATE searches SET {sets} WHERE id=%s", (*values, sid))


def save_companies(sid: str, companies: list[dict]) -> None:
    with pool.connection() as c, c.transaction():
        c.execute("DELETE FROM companies WHERE search_id=%s", (sid,))  # safe to repeat after a resume
        for co in companies:
            c.execute("""INSERT INTO companies (search_id, rank, first_rank, name, industry, score, employees, lat, lon,
                         website, description, data) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                      (sid, co["rank"], co["first_rank"], co["name"], co["industry"], co["score"], co["employees"],
                       co["lat"], co["lon"], co["website"], co["description"], Jsonb(co)))


def add_event(sid: str, step: str, kind: str, text: str = "", seconds: float | None = None) -> None:
    with pool.connection() as c:
        c.execute("INSERT INTO events (search_id, step, kind, text, seconds) VALUES (%s,%s,%s,%s,%s)", (sid, step, kind, text[:400], seconds))


def get_events(sid: str) -> list[dict]:
    with pool.connection() as c:
        return c.execute("SELECT step, kind, text, seconds, at FROM events WHERE search_id=%s ORDER BY id", (sid,)).fetchall()


def get_search(sid: str) -> dict | None:
    with pool.connection() as c:
        return c.execute("SELECT * FROM searches WHERE id=%s", (sid,)).fetchone()


def get_companies(sid: str) -> list[dict]:
    with pool.connection() as c:
        return [r["data"] for r in c.execute("SELECT data FROM companies WHERE search_id=%s ORDER BY rank", (sid,))]


def find_recent(osm: str, days: float) -> str | None:
    """A running search for this city, or a finished one that is still fresh."""
    with pool.connection() as c:
        row = c.execute("""SELECT id FROM searches WHERE osm=%s AND (status='running' OR
                           (status='done' AND finished_at > now() - %s * interval '1 day'))
                           ORDER BY (status='running') DESC, created_at DESC LIMIT 1""", (osm, days)).fetchone()
        return str(row["id"]) if row else None


def recent(n: int = 12) -> list[dict]:
    with pool.connection() as c:
        rows = c.execute("""SELECT * FROM (SELECT DISTINCT ON (osm) id, city, finished_at FROM searches
                            WHERE status='done' ORDER BY osm, finished_at DESC) t ORDER BY finished_at DESC LIMIT %s""", (n,))
        return [{"id": str(r["id"]), "city": r["city"], "finished_at": r["finished_at"].isoformat()} for r in rows]


def to_csv(companies: list[dict]) -> str:
    def safe(v):  # stops spreadsheet apps from running text as a formula
        v = "" if v is None else v
        return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t" else v
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["rank", "score", "company", "industry", "employees_company_wide", "employees_source", "canteen", "canteen_status",
                "decision_maker", "role", "signals", "rule_score", "ai_fit", "ai_reason", "reliability", "confirmed_by", "failed_checks", "open_jobs", "legal_name", "website", "address", "location_type", "lat", "lon", "description", "sources"])
    for c in companies:
        dm = c.get("decision_maker") or {}
        w.writerow([safe(x) for x in (
            c["rank"], c["score"], c["name"], c["industry"], c["employees"], c["employees_source"], c["canteen"]["value"],
            c["canteen"]["status"], dm.get("name"), dm.get("role"), "; ".join(s["label"] for s in c["signals"]), c["rule_score"], c.get("ai_fit"), c.get("ai_reason"), c.get("reliability"), ", ".join(c.get("confirmed_by", [])),
            "; ".join(x["text"] for x in c.get("checks", []) if not x["ok"]),
            c.get("open_jobs"), (c.get("register") or {}).get("name"), c["website"],
            c["address"], c["location_type"], c["lat"], c["lon"], c["description"], " ".join(c["sources"]))])
    return "\ufeff" + buf.getvalue()  # BOM so Excel shows umlauts correctly
