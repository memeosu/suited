from __future__ import annotations

import time

import pytest

from pokerapi import main as main_mod

from .conftest import make_client

EQ = "/api/v1/equity"


# ------------------------------------------------------------------ meta


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "0.1.0"}


def test_docs_and_openapi(client):
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    for p in (
        "/api/v1/equity",
        "/api/v1/ranges/parse",
        "/api/v1/solve/pushfold",
        "/health",
    ):
        assert p in paths
    assert "/api/v1/solve/toy" not in paths


# ------------------------------------------------------------------ equity


def test_equity_aa_vs_kk_preflop(client):
    r = client.post(EQ, json={"players": ["AsAh", "KdKc"], "method": "exact"})
    assert r.status_code == 200
    d = r.json()
    assert d["method"] == "exact"
    assert d["equity"][0] == pytest.approx(0.819, abs=0.01)
    assert sum(d["equity"]) == pytest.approx(1.0)
    assert d["cached"] is False and d["elapsed_ms"] > 0
    assert d["board"] == "" and len(d["players"]) == 2


def test_equity_flop_range_vs_hand(client):
    r = client.post(EQ, json={"players": ["AsAh", "KK, AKs"], "board": "Td7c2h"})
    assert r.status_code == 200
    d = r.json()
    assert d["board"] == "Td7c2h"
    assert len(d["equity"]) == len(d["win"]) == len(d["tie"]) == len(d["stderr"]) == 2
    assert d["equity"][0] > 0.7


def test_equity_montecarlo_seeded_deterministic(client):
    body = {"players": ["AsKs", "QhQd"], "method": "montecarlo", "iterations": 20000, "seed": 7}
    a = client.post(EQ, json=body).json()
    assert a["method"] == "montecarlo" and a["samples"] == 20000
    assert a["stderr"][0] > 0
    assert a["equity"][0] == pytest.approx(0.46, abs=0.03)
    b = client.post(EQ, json=body).json()
    assert b["cached"] is True and b["equity"] == a["equity"]


@pytest.mark.parametrize(
    "body",
    [
        {"players": ["AsAh"]},  # too few
        {"players": ["AsAh"] * 11},  # too many
        {"players": ["AsAh", "KdKc"], "iterations": 2_000_001},
        {"players": ["AsAh", "KdKc"], "iterations": 0},
        {"players": ["AsAh", "KdKc"], "method": "bogus"},
        {"players": ["AsAh", "KdKc"], "seed": -1},
        {"players": "AsAh"},
        {},
    ],
)
def test_equity_schema_validation(client, body):
    r = client.post(EQ, json=body)
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str)


@pytest.mark.parametrize(
    "body",
    [
        {"players": ["AsAh", "AsKd"]},  # duplicate card
        {"players": ["AsAh", "KdKc"], "board": "As7c2h"},  # board overlaps hand
        {"players": ["AsAh", "KdKc"], "board": "Td7c"},  # bad board length
        {"players": ["ZzZz", "KdKc"]},  # bad cards
        {"players": ["AsAh", "TT++"]},  # bad range
        {"players": ["AsAh", "KdKc"], "dead": "Qx"},
    ],
)
def test_equity_engine_errors_are_422(client, body):
    r = client.post(EQ, json=body)
    assert r.status_code == 422, r.text
    assert isinstance(r.json()["detail"], str) and r.json()["detail"]


def test_equity_cache_hit_is_faster_and_normalised(client):
    body = {"players": ["AsAh", "KK, AKs"], "board": "Td7c2h", "method": "exact"}
    miss = client.post(EQ, json=body).json()
    assert miss["cached"] is False
    # same request, differently written (range token order/case, dead order)
    body2 = {"players": ["AsAh", "AKs,kk"], "board": "Td7c2h", "method": "exact"}
    hit = client.post(EQ, json=body2).json()
    assert hit["cached"] is True
    assert hit["equity"] == miss["equity"]
    assert hit["elapsed_ms"] < miss["elapsed_ms"]


def test_equity_dead_order_normalised(client):
    base = {"players": ["AsAh", "KdKc"], "board": "Td7c2h", "method": "exact"}
    client.post(EQ, json={**base, "dead": "2c3c"})
    assert client.post(EQ, json={**base, "dead": "3c2c"}).json()["cached"] is True


def test_seedless_montecarlo_not_cached(client):
    body = {"players": ["AsKs", "QhQd"], "method": "montecarlo", "iterations": 2000}
    assert client.post(EQ, json=body).json()["cached"] is False
    assert client.post(EQ, json=body).json()["cached"] is False


def test_exact_cached_even_without_seed(client):
    body = {"players": ["AsAh", "KdKc"], "board": "Td7c2h"}  # auto -> exact
    assert client.post(EQ, json=body).json()["cached"] is False
    assert client.post(EQ, json=body).json()["cached"] is True


# ------------------------------------------------------------------ ranges


def test_ranges_parse(client):
    r = client.post("/api/v1/ranges/parse", json={"range": "TT+, AKs"})
    assert r.status_code == 200
    d = r.json()
    assert d["combos"] == 5 * 6 + 4
    assert d["percent"] == pytest.approx(100 * 34 / 1326)
    assert d["classes"] == ["AA", "AKs", "KK", "QQ", "JJ", "TT"] or set(d["classes"]) == {
        "AA",
        "KK",
        "QQ",
        "JJ",
        "TT",
        "AKs",
    }
    assert len(d["grid"]) == 13 and all(len(row) == 13 for row in d["grid"])
    assert d["grid"][0][0] == 1.0  # AA
    assert d["grid"][0][1] == 1.0  # AKs above the diagonal
    assert d["grid"][1][0] == 0.0  # AKo absent


def test_ranges_parse_errors(client):
    assert client.post("/api/v1/ranges/parse", json={"range": "XX+"}).status_code == 422
    assert client.post("/api/v1/ranges/parse", json={"range": ""}).status_code == 422
    assert client.post("/api/v1/ranges/parse", json={}).status_code == 422


# ------------------------------------------------------------------ pushfold


def _fake_result(stack):
    chart = {"AA": 1.0, "KK": 1.0}

    class R:
        def as_dict(self):
            return {
                "stack_bb": stack,
                "push": chart,
                "call": chart,
                "push_percent": 50.0,
                "call_percent": 30.0,
                "exploitability_bb": 0.001,
                "iterations": 100,
            }

    return R()


def test_pushfold_fake(client, monkeypatch):
    calls = []

    def fake_solve(stack_bb, **kw):
        calls.append(stack_bb)
        return _fake_result(stack_bb)

    monkeypatch.setattr(main_mod, "_load_solve_pushfold", lambda: fake_solve)
    r = client.post("/api/v1/solve/pushfold", json={"stack_bb": 10})
    assert r.status_code == 200
    d = r.json()
    assert d["stack_bb"] == 10 and d["push"]["AA"] == 1.0 and d["cached"] is False
    assert d["push_percent"] == 50.0
    assert client.post("/api/v1/solve/pushfold", json={"stack_bb": 10}).json()["cached"] is True
    assert calls == [10.0]


@pytest.mark.parametrize("stack", [0, 0.5, 51, "x"])
def test_pushfold_validation(client, stack):
    assert client.post("/api/v1/solve/pushfold", json={"stack_bb": stack}).status_code == 422


def test_pushfold_unavailable_is_501(client, monkeypatch):
    def boom():
        raise main_mod.SolverUnavailable("push/fold solver is not available in this engine build")

    monkeypatch.setattr(main_mod, "_load_solve_pushfold", boom)
    assert client.post("/api/v1/solve/pushfold", json={"stack_bb": 10}).status_code == 501


@pytest.mark.integration
def test_pushfold_real_engine():
    pytest.importorskip("pokerengine.solver.pushfold")
    with make_client(request_timeout_s=600) as c:
        try:
            r = c.post("/api/v1/solve/pushfold", json={"stack_bb": 10})
        except (ImportError, FileNotFoundError) as exc:  # engine module/data not built yet
            pytest.skip(f"real push/fold solver unavailable: {exc}")
        assert r.status_code == 200, r.text
        d = r.json()
        assert len(d["push"]) == 169 and len(d["call"]) == 169
        assert d["push"]["AA"] > 0.9
        assert 0 <= d["push_percent"] <= 100


# ------------------------------------------------------------------ infra


def test_timeout_returns_503(monkeypatch):
    def slow(req):
        time.sleep(0.5)
        return {}

    monkeypatch.setattr(main_mod, "_run_equity", slow)
    with make_client(request_timeout_s=0.05) as c:
        r = c.post(EQ, json={"players": ["AsAh", "KdKc"]})
    assert r.status_code == 503
    assert "timeout" in r.json()["detail"]


def test_rate_limit_429():
    with make_client(rate_limit_per_min=60, rate_limit_burst=3) as c:
        codes = [c.get("/api/v1/nope").status_code for _ in range(3)]
        assert 429 not in codes
        r = c.post("/api/v1/ranges/parse", json={"range": "AA"})
        assert r.status_code == 429
        assert r.json() == {"detail": "rate limit exceeded"}
        assert int(r.headers["retry-after"]) >= 1
        assert c.get("/health").status_code == 200  # exempt


def test_rate_limit_per_ip_forwarded():
    with make_client(rate_limit_per_min=60, rate_limit_burst=1, trust_proxy=True) as c:
        h1, h2 = {"x-forwarded-for": "1.1.1.1"}, {"x-forwarded-for": "2.2.2.2"}
        assert c.post("/api/v1/ranges/parse", json={"range": "AA"}, headers=h1).status_code == 200
        assert c.post("/api/v1/ranges/parse", json={"range": "AA"}, headers=h1).status_code == 429
        assert c.post("/api/v1/ranges/parse", json={"range": "AA"}, headers=h2).status_code == 200


def test_cors_headers(client):
    origin = "http://localhost:3000"
    r = client.get("/health", headers={"Origin": origin})
    assert r.headers["access-control-allow-origin"] == origin
    pre = client.options(
        EQ,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == origin
    bad = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in bad.headers


def test_cors_on_429():
    with make_client(rate_limit_per_min=60, rate_limit_burst=1) as c:
        c.get("/api/v1/nope")
        r = c.get("/api/v1/nope", headers={"Origin": "http://localhost:3000"})
        assert r.status_code == 429
        assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_settings_from_env():
    from pokerapi.settings import Settings

    s = Settings.from_env({"ALLOWED_ORIGINS": "https://a.app, https://b.app", "REDIS_URL": ""})
    assert s.allowed_origins == ["https://a.app", "https://b.app"]
    assert s.redis_url is None
