"""Prometheus metrics exposed on GET /metrics.

Prometheus *pulls* (scrapes) this endpoint every few seconds and stores the
numbers as time series. Grafana then queries Prometheus to draw the dashboard.

Metric types used:
  Counter   - only goes up (total requests, total expenses created)
  Histogram - counts observations into buckets (request duration) so we can
              compute averages and percentiles such as p95 latency
  Gauge     - can go up and down (current monthly subscription cost)
"""

from prometheus_client import Counter, Gauge, Histogram

# Technical metrics (the "RED" method: Rate, Errors, Duration)
HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["method", "path", "status"],  # labels -> one time series per combination
)

HTTP_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

# Business metrics (what the application actually does)
EXPENSES_CREATED = Counter(
    "expenses_created_total",
    "Number of expenses recorded",
    ["category"],
)

EXPENSE_AMOUNT = Counter(
    "expense_amount_try_total",
    "Total amount of recorded expenses in TRY",
    ["category"],
)

SUBSCRIPTIONS_MONTHLY_COST = Gauge(
    "subscriptions_monthly_cost_try",
    "Current monthly cost of all active subscriptions in TRY",
)

SUBSCRIPTIONS_ACTIVE = Gauge(
    "subscriptions_active",
    "Number of active subscriptions",
)
