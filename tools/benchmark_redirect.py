#!/usr/bin/env python3
"""Benchmark the redirect path: cache hit vs cache miss."""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
import uuid
from pathlib import Path

# Make repo-root imports work regardless of where the script is invoked from.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_DB = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg2://postgres:postgres@localhost:5432/shortener_test",
)
_REDIS = os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-url", default=_DB)
    ap.add_argument("--redis-url", default=_REDIS)
    ap.add_argument("--iterations", type=int, default=50)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if not args.force:
        low = args.db_url.lower()
        if "test" not in low and "benchmark" not in low:
            print(f"refusing to run against {args.db_url!r}: DB name must contain 'test' or 'benchmark'", file=sys.stderr)
            return 2

    os.environ["ENV"] = "test"
    os.environ["DATABASE_URL"] = args.db_url
    os.environ["REDIS_URL"] = args.redis_url
    os.environ["DISABLE_BACKGROUND_WORKER"] = "1"
    os.environ.setdefault("API_KEY_PEPPER", "benchmark-pepper")

    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker
    import redis as redis_lib

    from database import Base, get_db
    import main
    import app.api.routes_urls as routes_urls
    import app.api.routes_analytics as routes_analytics
    import app.worker.click_worker as worker_module
    from app.security.auth import _hash
    from models import URLMapping, APIKey
    from fastapi.testclient import TestClient

    engine = create_engine(args.db_url)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)

    query_counter = {"n": 0}

    @event.listens_for(engine, "before_cursor_execute")
    def _count(conn, cursor, statement, parameters, context, executemany):
        query_counter["n"] += 1

    raw_key = f"bench-{uuid.uuid4().hex[:8]}"
    owner = f"bench-owner-{uuid.uuid4().hex[:6]}"
    short_code = f"b{uuid.uuid4().hex[:7]}"
    db = Session()
    try:
        db.add(APIKey(key_hash=_hash(raw_key), owner_id=owner))
        db.add(URLMapping(short_code=short_code, original_url="https://example.com/benchmark", owner_id=owner))
        db.commit()
    finally:
        db.close()

    TestSessionLocal = sessionmaker(bind=engine)

    def override_get_db():
        s = TestSessionLocal()
        try:
            yield s
        finally:
            s.close()

    main.app.dependency_overrides[get_db] = override_get_db
    real_redis = redis_lib.from_url(args.redis_url, decode_responses=True)
    real_redis.flushdb()
    routes_urls.redis_client = real_redis
    routes_analytics.redis_client = real_redis
    worker_module.redis_client = real_redis
    routes_urls.limiter.enabled = False

    def timed_get(path: str) -> float:
        t = time.perf_counter()
        resp = client.get(path, follow_redirects=False)
        elapsed = time.perf_counter() - t
        assert resp.status_code == 307, f"expected 307, got {resp.status_code}"
        return elapsed

    hit_times, hit_db = [], []
    miss_times, miss_db = [], []

    with TestClient(main.app) as client:
        for _ in range(args.iterations):
            real_redis.delete(f"url:{short_code}")
            query_counter["n"] = 0
            miss_times.append(timed_get(f"/{short_code}"))
            miss_db.append(query_counter["n"])

        client.get(f"/{short_code}", follow_redirects=False)
        for _ in range(args.iterations):
            query_counter["n"] = 0
            hit_times.append(timed_get(f"/{short_code}"))
            hit_db.append(query_counter["n"])

    def summary(name, times, queries):
        p50 = statistics.median(times) * 1000
        p95 = statistics.quantiles(times, n=20)[-1] * 1000 if len(times) >= 20 else max(times) * 1000
        return f"{name}: p50={p50:7.2f} ms  p95={p95:7.2f} ms  db_queries_per_request={statistics.median(queries):.0f}"

    print()
    print(f"iterations={args.iterations}  short_code={short_code}")
    print(summary("cache hit ", hit_times, hit_db))
    print(summary("cache miss", miss_times, miss_db))
    print()

    hit_q = statistics.median(hit_db)
    if hit_q != 0:
        print(f"WARNING: cache hit path executed {hit_q} SQL queries per request (expected 0).", file=sys.stderr)
        return 1

    print("OK: cache hit path executed 0 SQL queries per request.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())