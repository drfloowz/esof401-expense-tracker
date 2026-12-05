"""Generate demo traffic against the API: normal requests plus a few errors.

Usage:
    python scripts/generate_traffic.py                       # 60 seconds against localhost:8000
    python scripts/generate_traffic.py --duration 300
    python scripts/generate_traffic.py --url http://localhost:8000 --duration 30

NOTE: the data is written into the real database. Before using the app for real,
reset it with `docker compose down -v`.

Only the Python standard library is used, so no installation is needed.
Mix of requests (approximate):
    ~70% normal  : create/list expenses, list subscriptions, monthly summary
    ~15% invalid : negative amount (422), bad month (400), unknown id (404)
    ~15% other   : add subscriptions, upcoming renewals, health checks
Server-side 5xx errors and slow responses come from CHAOS_ERROR_RATE / CHAOS_SLOW_RATE
in docker-compose.yml.
"""

import argparse
import json
import random
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, timedelta

CATEGORIES = ["food", "transport", "rent", "bills", "entertainment", "education", "health", "shopping"]
SUBSCRIPTIONS = [("Netflix", 229.99), ("Spotify", 99.0), ("YouTube Premium", 79.99), ("iCloud", 39.99),
                 ("ChatGPT Plus", 700.0), ("GitHub Pro", 140.0), ("Gym", 1500.0)]


def call(base: str, method: str, path: str, body: dict | None = None) -> int:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
        return 0  # connection problem


def one_request(base: str) -> tuple[str, int]:
    r = random.random()
    today = date.today()
    if r < 0.30:
        body = {"amount": round(random.uniform(20, 1500), 2), "category": random.choice(CATEGORIES),
                "description": "demo traffic", "spent_on": (today - timedelta(days=random.randint(0, 20))).isoformat()}
        return "POST /expenses", call(base, "POST", "/expenses", body)
    if r < 0.45:
        return "GET /expenses", call(base, "GET", f"/expenses?month={today:%Y-%m}")
    if r < 0.55:
        return "GET /summary", call(base, "GET", "/summary")
    if r < 0.65:
        return "GET /subscriptions", call(base, "GET", "/subscriptions?upcoming_days=7")
    if r < 0.70:
        name, price = random.choice(SUBSCRIPTIONS)
        body = {"name": name, "price": price, "billing_cycle": random.choice(["monthly", "monthly", "yearly"]),
                "next_renewal": (today + timedelta(days=random.randint(0, 30))).isoformat()}
        return "POST /subscriptions", call(base, "POST", "/subscriptions", body)
    if r < 0.75:
        return "GET /health", call(base, "GET", "/health")
    # ---- intentionally bad requests -> WARNING logs and 4xx metrics ----
    if r < 0.82:
        return "POST /expenses (invalid)", call(base, "POST", "/expenses", {"amount": -10, "category": "food"})
    if r < 0.89:
        return "GET /summary (bad month)", call(base, "GET", "/summary?month=2026-13")
    if r < 0.95:
        return "DELETE /expenses (missing)", call(base, "DELETE", f"/expenses/{random.randint(100000, 999999)}")
    return "GET /does-not-exist", call(base, "GET", "/does-not-exist")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--duration", type=int, default=60, help="seconds to run")
    parser.add_argument("--rps", type=float, default=5, help="requests per second")
    args = parser.parse_args()

    stats: Counter = Counter()
    end = time.time() + args.duration
    print(f"Sending traffic to {args.url} for {args.duration}s (~{args.rps} req/s) ...")
    while time.time() < end:
        name, status = one_request(args.url.rstrip("/"))
        stats[(name, status)] += 1
        time.sleep(1 / args.rps)

    print("\nRequests sent (endpoint, status): count")
    for (name, status), n in sorted(stats.items()):
        print(f"  {name:28s} {status:>3}  x{n}")
    print(f"\nTotal: {sum(stats.values())}   5xx: {sum(n for (_, s), n in stats.items() if s >= 500)}")


if __name__ == "__main__":
    main()
