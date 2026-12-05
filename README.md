# Expense & Subscription Tracker — ESOF401 Final Project

**From Code to Production: Package, Deploy and Observe a Small Application**
Oğuz Çiçek · 20222022406 · Software Engineering · İstanbul Nişantaşı University

A small personal-finance web API: record daily **expenses**, track **subscriptions**
(Netflix, Spotify, iCloud …) with their renewal dates, and get a **monthly summary** that
combines both and checks a monthly budget. It is packaged with Docker, built/tested/published
by GitHub Actions, and observed with Prometheus + Grafana (metrics) and Grafana Loki (logs).

| Phase | Tool | Files |
|---|---|---|
| Packaging | **Docker + Docker Compose** | `Dockerfile`, `docker-compose.yml` |
| Deployment (CI/CD) | **GitHub Actions** | `.github/workflows/ci-cd.yml` |
| Monitoring | **Prometheus + Grafana** | `monitoring/prometheus/*`, `monitoring/grafana/*` |
| Logging (bonus) | **Grafana Loki + Grafana Alloy** | `logging/loki-config.yml`, `logging/config.alloy` |

## Architecture

![Architecture](docs/architecture.png)

Evidence screenshots from a real run are in [`docs/screenshots/`](docs/screenshots).

<details><summary>Mermaid version</summary>


```mermaid
flowchart LR
    dev[Developer] -- git push --> gh[GitHub repo]
    gh --> gha["GitHub Actions<br/>build → test → package → deploy-check"]
    gha -- docker push --> ghcr[(GitHub Container Registry)]

    subgraph compose["docker compose (one machine)"]
        app["Expense Tracker API<br/>FastAPI :8000"]
        prom["Prometheus :9090<br/>+ alert rules"]
        alloy["Grafana Alloy"]
        loki["Loki :3100"]
        graf["Grafana :3000<br/>dashboard"]
    end

    user[User / traffic script] -- HTTP --> app
    prom -- "scrape /metrics every 5s" --> app
    app -- "JSON logs on stdout" --> alloy
    alloy -- push logs --> loki
    graf -- PromQL --> prom
    graf -- LogQL --> loki
```

</details>

## API

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Application and database status |
| GET | `/metrics` | Prometheus metrics |
| POST / GET | `/expenses` | Add an expense / list (`?month=2026-12&category=food`) |
| DELETE | `/expenses/{id}` | Delete an expense |
| POST / GET | `/subscriptions` | Add a subscription / list (`?upcoming_days=7` → renewing soon) |
| DELETE | `/subscriptions/{id}` | Delete a subscription |
| GET | `/summary?month=YYYY-MM` | Expenses by category + monthly subscription cost + budget check |

Interactive documentation (Swagger UI): **http://localhost:8000/docs**

```bash
curl -X POST localhost:8000/expenses -H 'Content-Type: application/json' \
     -d '{"amount": 250, "category": "food", "description": "groceries"}'
curl -X POST localhost:8000/subscriptions -H 'Content-Type: application/json' \
     -d '{"name": "Spotify", "price": 99, "billing_cycle": "monthly", "next_renewal": "2026-12-20"}'
curl localhost:8000/summary
```

Logs are structured JSON with levels INFO / WARNING / ERROR, e.g.
`{"level": "WARNING", "message": "monthly budget exceeded", "owner": "Oguz Cicek (20222022406)", ...}`

## Run everything (Docker)

Requirements: Docker Desktop (or Docker Engine + Compose v2), ~8 GB RAM.

```bash
git clone https://github.com/drfloowz/esof401-expense-tracker.git
cd esof401-expense-tracker
cp .env.example .env          # optional: change the Grafana admin password
docker compose up -d --build
```

| Service | URL | Login |
|---|---|---|
| API (Swagger) | http://localhost:8000/docs | – |
| Grafana dashboard | http://localhost:3000 | anonymous view; admin / value in `.env` (default `admin`) |
| Prometheus | http://localhost:9090 (alerts: `/alerts`, targets: `/targets`) | – |
| Alloy pipeline UI | http://localhost:12345 | – |

Generate demo traffic (normal requests + errors), then open the Grafana dashboard
**"Oguz Cicek (20222022406) - Expense Tracker - ESOF401"**:

```bash
python3 scripts/generate_traffic.py --duration 120
```

Check everything end to end (the same script the pipeline runs; needs `curl` and `jq`):

```bash
bash scripts/smoke_test.sh
```

Stop: `docker compose down` (add `-v` to also delete the stored data).

> **Demo fault injection:** in `docker-compose.yml`, `CHAOS_ERROR_RATE=0.05` and
> `CHAOS_SLOW_RATE=0.05` make about 5% of requests fail with HTTP 500 and 5% respond slowly,
> so errors and latency are visible in the tools. Set both to `0` for normal use:
> `CHAOS_ERROR_RATE=0 CHAOS_SLOW_RATE=0 docker compose up -d`.

### Useful queries

- **Prometheus / Grafana (PromQL)**
  - request rate: `sum by (path) (rate(http_requests_total[1m]))`
  - p95 latency: `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[1m])))`
- **Loki (Grafana → Explore → Loki, LogQL)**
  - only errors: `{job="expense-tracker", level="ERROR"}`
  - search text: `{job="expense-tracker"} |= "budget"`
  - JSON field filter: `{job="expense-tracker"} | json | status >= 400`

## Run without Docker (development)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -v                                  # run the tests
uvicorn app.main:app --reload              # http://localhost:8000/docs
```

## CI/CD pipeline

`.github/workflows/ci-cd.yml` runs on every push / pull request to `main`:

1. **build** – install dependencies, lint with ruff, compile
2. **test** – `pytest`
3. **package** – build the Docker image and push it to GHCR
   (`ghcr.io/drfloowz/esof401-expense-tracker:latest` and `:sha-<commit>`) using the built-in `GITHUB_TOKEN`
4. **deploy-check** – start the whole stack with `docker compose` on the runner and run
   `scripts/smoke_test.sh` (health, Prometheus target up, logs in Loki, Grafana dashboard provisioned)

No passwords, tokens or keys are stored in this repository: GHCR uses the automatic
`GITHUB_TOKEN`, and the Grafana password comes from the `.env` file (ignored by git).

## Project structure

```
app/                      FastAPI application (main.py, db.py, metrics.py, logging_setup.py)
tests/                    pytest tests
scripts/                  generate_traffic.py, smoke_test.sh
Dockerfile                container image
docker-compose.yml        app + Prometheus + Grafana + Loki + Alloy
monitoring/prometheus/    prometheus.yml (scrape config), alert-rules.yml
monitoring/grafana/       provisioned data sources + dashboard JSON
logging/                  loki-config.yml, config.alloy (log shipping)
.github/workflows/        ci-cd.yml
```
