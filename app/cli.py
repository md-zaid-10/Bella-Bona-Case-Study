"""Scheduled or one-line runs:  python -m app.cli --city Hamburg --csv hamburg.csv"""
import argparse
import atexit
import sys

from . import graph, sources, store


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--city", required=True)
    p.add_argument("--csv", help="also write the ranked list to this file")
    a = p.parse_args()
    found = sources.find_places(a.city)
    if not found:
        print(f"No city called {a.city} was found.")
        return 1
    store.init()
    atexit.register(store.pool.close)
    graph.setup_checkpoints()
    place = found[0]
    sid = store.create_search(place)
    print(f"Searching {place['label']} ...")
    graph.run(sid, place)
    row, companies = store.get_search(sid), store.get_companies(sid)
    if row["status"] != "done":
        print("Failed:", row["error"])
        return 1
    for c in companies:
        print(f"{c['rank']:>3}  {c['score']:>5}  {c['name']}  ({c['industry']})")
    if a.csv:
        with open(a.csv, "w", encoding="utf-8", newline="") as f:
            f.write(store.to_csv(companies))
    return 0


if __name__ == "__main__":
    sys.exit(main())
