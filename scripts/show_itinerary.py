"""Pretty-print /api/plan, /api/replan or /api/traces JSON from stdin (used by demo_backend.sh)."""

import json
import sys


def show_traces(spans):
    for s in spans:
        print(f"  {s['trace_id']}  {s['stage']:22} {s['status']:5} {s['duration_ms']:>8} ms")


def show_itinerary(body):
    it = body.get("itinerary", body)

    if "status" in body:
        print("status:", body["status"], "| affected:", body["affected_poi_ids"], "|", body["message"])
        for c in body["changes"]:
            print(f"  {c['action']:8} {c['name']:32} {c.get('from') or '-':>5} -> {c.get('to') or '-'}")

    print(f"itinerary {it['itinerary_id']} v{it['version']} feasible={it['feasible']} "
          f"cost={it['totals']['cost']}/{it['budget']}")

    for message in it["violations"] + it["warnings"]:
        print("  !", message)

    for day in it["days"]:
        print(f"  Day {day['day']} ({day['date']})")
        for v in day["visits"]:
            kind = "indoor " if v["indoor"] else "outdoor"
            print(f"    {v['arrival']}-{v['departure']}  {kind}  {v['name']}  [{v['status']}]")


def main():
    body = json.load(sys.stdin)

    if isinstance(body, list):
        show_traces(body)
    else:
        show_itinerary(body)


if __name__ == "__main__":
    main()
