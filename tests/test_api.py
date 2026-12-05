"""Automated tests - run with `pytest` locally and in the GitHub Actions pipeline.

Each test gets a fresh, empty SQLite file in a temporary folder, so tests
never touch real data and do not depend on each other.
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    from app import main

    monkeypatch.setattr(main, "CHAOS_ERROR_RATE", 0.0)
    monkeypatch.setattr(main, "CHAOS_SLOW_RATE", 0.0)
    with TestClient(main.app) as c:  # "with" runs startup (creates tables)
        yield c


def test_health_returns_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"


def test_create_and_list_expense(client):
    r = client.post("/expenses", json={"amount": 120.5, "category": "Food", "spent_on": "2026-12-01"})
    assert r.status_code == 201
    assert r.json()["category"] == "food"  # normalised to lower case

    items = client.get("/expenses", params={"month": "2026-12"}).json()
    assert len(items) == 1
    assert items[0]["amount"] == 120.5


def test_invalid_expense_is_rejected(client):
    r = client.post("/expenses", json={"amount": -5, "category": "food"})
    assert r.status_code == 422


def test_delete_missing_expense_returns_404(client):
    assert client.delete("/expenses/9999").status_code == 404


def test_upcoming_subscriptions_filter(client):
    soon = (date.today() + timedelta(days=2)).isoformat()
    later = (date.today() + timedelta(days=40)).isoformat()
    client.post("/subscriptions", json={"name": "Spotify", "price": 60, "next_renewal": soon})
    client.post("/subscriptions", json={"name": "iCloud", "price": 480, "billing_cycle": "yearly", "next_renewal": later})

    upcoming = client.get("/subscriptions", params={"upcoming_days": 7}).json()
    assert [s["name"] for s in upcoming] == ["Spotify"]
    assert len(client.get("/subscriptions").json()) == 2


def test_summary_combines_expenses_and_subscriptions(client):
    month = date.today().strftime("%Y-%m")
    client.post("/expenses", json={"amount": 100, "category": "food"})
    client.post("/expenses", json={"amount": 50, "category": "transport"})
    client.post("/subscriptions", json={"name": "Netflix", "price": 200, "next_renewal": date.today().isoformat()})
    client.post("/subscriptions", json={"name": "Domain", "price": 120, "billing_cycle": "yearly", "next_renewal": date.today().isoformat()})

    s = client.get("/summary", params={"month": month}).json()
    assert s["expenses_total"] == 150
    assert s["subscriptions_monthly_cost"] == 210  # 200 + 120/12
    assert s["total"] == 360
    assert s["by_category"] == {"food": 100, "transport": 50}


def test_summary_rejects_bad_month(client):
    assert client.get("/summary", params={"month": "2026-13"}).status_code == 400


def test_metrics_endpoint_exposes_request_counter(client):
    client.get("/health")
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "http_requests_total" in r.text


def test_unhandled_error_returns_500(client, monkeypatch):
    from app import main

    monkeypatch.setattr(main, "CHAOS_ERROR_RATE", 1.0)  # force the simulated failure
    r = client.get("/summary")
    assert r.status_code == 500
