"""Personal Expense & Subscription Tracker - a small FastAPI web API.

Endpoints
  GET    /health                     application + database status
  GET    /metrics                    Prometheus metrics (scraped by Prometheus)
  POST   /expenses                   record an expense
  GET    /expenses?month=&category=  list expenses
  DELETE /expenses/{id}              delete an expense
  POST   /subscriptions              add a subscription (Netflix, Spotify, ...)
  GET    /subscriptions?upcoming_days=N   list (or only those renewing soon)
  DELETE /subscriptions/{id}         delete a subscription
  GET    /summary?month=YYYY-MM      monthly total = expenses + subscriptions, budget check
"""

import os
import random
import re
import time
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from app import db
from app.logging_setup import APP_OWNER, setup_logging
from app.metrics import (
    EXPENSE_AMOUNT,
    EXPENSES_CREATED,
    HTTP_DURATION,
    HTTP_REQUESTS,
    SUBSCRIPTIONS_ACTIVE,
    SUBSCRIPTIONS_MONTHLY_COST,
)

APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
MONTHLY_BUDGET = float(os.getenv("MONTHLY_BUDGET", "15000"))  # TRY
# Fault injection for the demo ("chaos"): a small share of requests fail or are slow,
# so errors and latency become visible in Grafana/Loki. Both are 0 by default.
CHAOS_ERROR_RATE = float(os.getenv("CHAOS_ERROR_RATE", "0"))
CHAOS_SLOW_RATE = float(os.getenv("CHAOS_SLOW_RATE", "0"))

log = setup_logging()
START_TIME = time.time()
MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


# ---------- request/response models (validated automatically by Pydantic) ----------
class ExpenseIn(BaseModel):
    amount: float = Field(gt=0, le=10_000_000, description="Amount in TRY")
    category: str = Field(min_length=1, max_length=30, examples=["food"])
    description: str = Field(default="", max_length=200)
    spent_on: date = Field(default_factory=date.today)


class SubscriptionIn(BaseModel):
    name: str = Field(min_length=1, max_length=50, examples=["Spotify"])
    price: float = Field(gt=0, le=1_000_000)
    billing_cycle: Literal["monthly", "yearly"] = "monthly"
    next_renewal: date


# ---------- helpers ----------
def monthly_cost(price: float, cycle: str) -> float:
    return price if cycle == "monthly" else price / 12


def refresh_subscription_gauges() -> None:
    with db.connect() as conn:
        rows = conn.execute("SELECT price, billing_cycle FROM subscriptions").fetchall()
    SUBSCRIPTIONS_ACTIVE.set(len(rows))
    SUBSCRIPTIONS_MONTHLY_COST.set(sum(monthly_cost(r["price"], r["billing_cycle"]) for r in rows))


def check_month(month: str) -> str:
    if not MONTH_RE.match(month):
        log.warning("invalid month parameter", extra={"fields": {"month": month}})
        raise HTTPException(status_code=400, detail="month must look like YYYY-MM")
    return month


def maybe_chaos(endpoint: str) -> None:
    if CHAOS_SLOW_RATE and random.random() < CHAOS_SLOW_RATE:
        delay = random.uniform(0.5, 1.5)
        log.warning("slow request injected", extra={"fields": {"endpoint": endpoint, "delay_s": round(delay, 2)}})
        time.sleep(delay)
    if CHAOS_ERROR_RATE and random.random() < CHAOS_ERROR_RATE:
        raise RuntimeError(f"simulated failure in {endpoint}")


# ---------- application ----------
@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    refresh_subscription_gauges()
    log.info("application started", extra={"fields": {"version": APP_VERSION, "budget": MONTHLY_BUDGET}})
    yield
    log.info("application stopped")


app = FastAPI(title="Expense & Subscription Tracker", version=APP_VERSION, lifespan=lifespan)


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    """Runs around EVERY request: measures duration, counts it, writes one log line."""
    start = time.perf_counter()
    try:
        response = await call_next(request)
        status = response.status_code
    except Exception:
        status = 500
        log.exception(  # .exception = ERROR level + stack trace
            "unhandled error",
            extra={"fields": {"method": request.method, "path": request.url.path}},
        )
        response = JSONResponse({"detail": "internal server error"}, status_code=500)

    duration = time.perf_counter() - start
    # Use the route template (/expenses/{expense_id}) not the raw URL, so the number
    # of time series stays small ("low cardinality").
    route = request.scope.get("route")
    path = route.path if route else "unmatched"

    if path != "/metrics":
        HTTP_REQUESTS.labels(request.method, path, str(status)).inc()
        HTTP_DURATION.labels(request.method, path).observe(duration)

    if path not in ("/metrics", "/health"):  # keep logs readable
        fields = {
            "method": request.method,
            "path": request.url.path,
            "route": path,
            "status": status,
            "duration_ms": round(duration * 1000, 2),
        }
        if status >= 500:
            log.error("request failed", extra={"fields": fields})
        elif status >= 400:
            log.warning("client error", extra={"fields": fields})
        else:
            log.info("request completed", extra={"fields": fields})
    return response


@app.get("/health")
def health():
    database_ok = db.ping()
    body = {
        "status": "ok" if database_ok else "degraded",
        "database": "ok" if database_ok else "unreachable",
        "version": APP_VERSION,
        "owner": APP_OWNER,
        "uptime_seconds": round(time.time() - START_TIME, 1),
    }
    if not database_ok:
        log.error("health check failed: database unreachable")
        return JSONResponse(body, status_code=503)
    return body


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# ----- expenses -----
@app.post("/expenses", status_code=201)
def create_expense(expense: ExpenseIn):
    maybe_chaos("create_expense")
    category = expense.category.strip().lower()
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO expenses (amount, category, description, spent_on) VALUES (?, ?, ?, ?)",
            (expense.amount, category, expense.description, expense.spent_on.isoformat()),
        )
        new_id = cur.lastrowid
    EXPENSES_CREATED.labels(category).inc()
    EXPENSE_AMOUNT.labels(category).inc(expense.amount)
    log.info("expense created", extra={"fields": {"expense_id": new_id, "amount": expense.amount, "category": category}})
    if expense.amount >= MONTHLY_BUDGET * 0.25:
        log.warning("large expense", extra={"fields": {"expense_id": new_id, "amount": expense.amount}})
    return {"id": new_id, **expense.model_dump(mode="json"), "category": category}


@app.get("/expenses")
def list_expenses(month: str | None = None, category: str | None = None):
    maybe_chaos("list_expenses")
    sql, params = "SELECT * FROM expenses WHERE 1=1", []
    if month:
        sql += " AND substr(spent_on, 1, 7) = ?"
        params.append(check_month(month))
    if category:
        sql += " AND category = ?"
        params.append(category.strip().lower())
    with db.connect() as conn:
        rows = conn.execute(sql + " ORDER BY spent_on DESC, id DESC", params).fetchall()
    return [dict(r) for r in rows]


@app.delete("/expenses/{expense_id}", status_code=204)
def delete_expense(expense_id: int):
    with db.connect() as conn:
        deleted = conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,)).rowcount
    if not deleted:
        raise HTTPException(status_code=404, detail="expense not found")
    log.info("expense deleted", extra={"fields": {"expense_id": expense_id}})
    return Response(status_code=204)


# ----- subscriptions -----
@app.post("/subscriptions", status_code=201)
def create_subscription(sub: SubscriptionIn):
    maybe_chaos("create_subscription")
    with db.connect() as conn:
        cur = conn.execute(
            "INSERT INTO subscriptions (name, price, billing_cycle, next_renewal) VALUES (?, ?, ?, ?)",
            (sub.name, sub.price, sub.billing_cycle, sub.next_renewal.isoformat()),
        )
        new_id = cur.lastrowid
    refresh_subscription_gauges()
    log.info("subscription added", extra={"fields": {"subscription_id": new_id, "name": sub.name, "price": sub.price}})
    return {"id": new_id, **sub.model_dump(mode="json")}


@app.get("/subscriptions")
def list_subscriptions(upcoming_days: int | None = Query(default=None, ge=0, le=365)):
    maybe_chaos("list_subscriptions")
    sql, params = "SELECT * FROM subscriptions", []
    if upcoming_days is not None:
        today = date.today()
        sql += " WHERE next_renewal BETWEEN ? AND ?"
        params = [today.isoformat(), (today + timedelta(days=upcoming_days)).isoformat()]
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute(sql + " ORDER BY next_renewal", params).fetchall()]

    soon = date.today() + timedelta(days=3)
    for r in rows:
        if date.fromisoformat(r["next_renewal"]) <= soon:
            log.warning("subscription renews soon", extra={"fields": {"name": r["name"], "next_renewal": r["next_renewal"]}})
        r["monthly_cost"] = round(monthly_cost(r["price"], r["billing_cycle"]), 2)
    return rows


@app.delete("/subscriptions/{subscription_id}", status_code=204)
def delete_subscription(subscription_id: int):
    with db.connect() as conn:
        deleted = conn.execute("DELETE FROM subscriptions WHERE id = ?", (subscription_id,)).rowcount
    if not deleted:
        raise HTTPException(status_code=404, detail="subscription not found")
    refresh_subscription_gauges()
    log.info("subscription deleted", extra={"fields": {"subscription_id": subscription_id}})
    return Response(status_code=204)


# ----- summary -----
@app.get("/summary")
def summary(month: str | None = None):
    maybe_chaos("summary")
    month = check_month(month) if month else date.today().strftime("%Y-%m")
    with db.connect() as conn:
        by_cat = conn.execute(
            "SELECT category, ROUND(SUM(amount), 2) AS total FROM expenses "
            "WHERE substr(spent_on, 1, 7) = ? GROUP BY category ORDER BY total DESC",
            (month,),
        ).fetchall()
        subs = conn.execute("SELECT price, billing_cycle FROM subscriptions").fetchall()

    expenses_total = round(sum(r["total"] for r in by_cat), 2)
    subs_total = round(sum(monthly_cost(s["price"], s["billing_cycle"]) for s in subs), 2)
    total = round(expenses_total + subs_total, 2)
    exceeded = total > MONTHLY_BUDGET
    if exceeded:
        log.warning("monthly budget exceeded", extra={"fields": {"month": month, "total": total, "budget": MONTHLY_BUDGET}})

    return {
        "month": month,
        "expenses_total": expenses_total,
        "by_category": {r["category"]: r["total"] for r in by_cat},
        "subscriptions_monthly_cost": subs_total,
        "total": total,
        "budget": MONTHLY_BUDGET,
        "budget_remaining": round(MONTHLY_BUDGET - total, 2),
        "budget_exceeded": exceeded,
    }
