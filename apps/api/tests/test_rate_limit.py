"""Per-key rate limiting."""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from api_fakes import FakeProvider
from nexushub_api.deps import get_provider_factory
from nexushub_api.main import create_app
from nexushub_api.ratelimit import RateLimiter, retry_after_header
from nexushub_api.settings import Settings


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_bucket_allows_bursts_then_refills():
    clock = FakeClock()
    limiter = RateLimiter(60, clock=clock)  # one token per second
    assert all(limiter.acquire("k") is None for _ in range(60))
    wait = limiter.acquire("k")
    assert wait == pytest.approx(1.0)
    clock.now += 1.0
    assert limiter.acquire("k") is None
    assert limiter.acquire("k") is not None


def test_buckets_are_independent_per_key():
    limiter = RateLimiter(1, clock=FakeClock())
    assert limiter.acquire("a") is None
    assert limiter.acquire("a") is not None
    assert limiter.acquire("b") is None


def test_zero_disables_the_limit():
    limiter = RateLimiter(0)
    assert not limiter.enabled
    assert all(limiter.acquire("k") is None for _ in range(1000))


def test_limiter_is_thread_safe():
    limiter = RateLimiter(500, clock=FakeClock())
    allowed: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(100):
            ok = limiter.acquire("shared") is None
            with lock:
                allowed.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(allowed) == 500  # never more than the bucket holds


def test_eviction_keeps_memory_bounded():
    clock = FakeClock()
    limiter = RateLimiter(10, clock=clock, max_keys=100)
    for index in range(1000):
        limiter.acquire(f"key-{index}")
        clock.now += 0.001
    assert len(limiter._buckets) <= 100


def test_retry_after_header_rounds_up():
    assert retry_after_header(0.01) == "1"
    assert retry_after_header(2.2) == "3"


def _app(tmp_path, **limits):
    settings = Settings(database_url=f"sqlite:///{tmp_path}/rl.db", _env_file=None, **limits)
    app = create_app(settings)
    app.dependency_overrides[get_provider_factory] = lambda: (
        lambda name, **kwargs: FakeProvider(**kwargs)
    )
    return app


def _bootstrap(http):
    key = http.post("/v1/api-keys", json={"name": "k"}).json()["key"]
    return {"Authorization": f"Bearer {key}"}


def test_request_budget_returns_429_with_retry_after(tmp_path):
    with TestClient(_app(tmp_path, rate_limit_per_minute=3)) as http:
        headers = _bootstrap(http)
        codes = [http.get("/v1/agents", headers=headers).status_code for _ in range(4)]
        limited = http.get("/v1/agents", headers=headers)
    assert codes == [200, 200, 200, 429]
    assert limited.json()["error"]["code"] == "rate_limited"
    assert int(limited.headers["retry-after"]) >= 1


def test_run_budget_is_separate_and_stricter(tmp_path):
    with TestClient(_app(tmp_path, run_rate_limit_per_minute=2)) as http:
        headers = _bootstrap(http)
        agent = http.post("/v1/agents", json={"name": "a"}, headers=headers).json()
        url = f"/v1/agents/{agent['id']}/runs"
        codes = [
            http.post(url, json={"input": "hi"}, headers=headers).status_code for _ in range(3)
        ]
        stream = http.post(f"{url}/stream", json={"input": "hi"}, headers=headers)
        # Reads are unaffected by the run budget.
        reads = http.get("/v1/runs", headers=headers)
    assert codes == [201, 201, 429]
    assert stream.status_code == 429
    assert reads.status_code == 200
    assert reads.json()["total"] == 2  # rejected runs leave no rows behind


def test_unauthenticated_requests_are_not_charged(tmp_path):
    with TestClient(_app(tmp_path, rate_limit_per_minute=1)) as http:
        headers = _bootstrap(http)
        for _ in range(5):
            assert http.get("/v1/agents").status_code == 401
        assert http.get("/v1/agents", headers=headers).status_code == 200
