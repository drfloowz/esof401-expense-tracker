#!/usr/bin/env bash
# End-to-end check of the running docker compose stack.
# Used by the CI pipeline ("deploy-check" job) and can be run locally after `docker compose up -d`.
#   1. API /health answers
#   2. traffic is generated
#   3. Prometheus scrapes the app (up == 1) and has request metrics
#   4. Loki received application logs, with a level label
#   5. Grafana is healthy and the dashboard + data sources were provisioned
set -euo pipefail

APP=${APP_URL:-http://localhost:8000}
PROM=${PROM_URL:-http://localhost:9090}
LOKI=${LOKI_URL:-http://localhost:3100}
GRAFANA=${GRAFANA_URL:-http://localhost:3000}
GF_AUTH=${GRAFANA_ADMIN_USER:-admin}:${GRAFANA_ADMIN_PASSWORD:-admin}

# retry <description> <command...>: try for up to ~90 seconds
retry() {
  local what=$1; shift
  for _ in $(seq 1 45); do
    if "$@" >/dev/null 2>&1; then echo "OK   $what"; return 0; fi
    sleep 2
  done
  echo "FAIL $what"; return 1
}

retry "app /health"            curl -fsS "$APP/health"
retry "loki ready"             curl -fsS "$LOKI/ready"
retry "grafana healthy"        curl -fsS "$GRAFANA/api/health"

echo "---- generating traffic for 20s ----"
python3 scripts/generate_traffic.py --url "$APP" --duration 20 --rps 10

prom_up()      { curl -fsS "$PROM/api/v1/query" --data-urlencode 'query=up{job="expense-tracker"}' | jq -e '.data.result[0].value[1] == "1"'; }
prom_metrics() { curl -fsS "$PROM/api/v1/query" --data-urlencode 'query=sum(http_requests_total{job="expense-tracker"})' | jq -e '(.data.result[0].value[1] | tonumber) > 0'; }
loki_logs()    { curl -fsS -G "$LOKI/loki/api/v1/query_range" --data-urlencode 'query={job="expense-tracker", level="INFO"}' --data-urlencode 'limit=5' | jq -e '.data.result | length > 0'; }
loki_warn()    { curl -fsS -G "$LOKI/loki/api/v1/query_range" --data-urlencode 'query={job="expense-tracker", level="WARNING"}' --data-urlencode 'limit=5' | jq -e '.data.result | length > 0'; }
loki_err()     { curl -fsS -G "$LOKI/loki/api/v1/query_range" --data-urlencode 'query={job="expense-tracker", level="ERROR"}' --data-urlencode 'limit=5' | jq -e '.data.result | length > 0'; }
gf_dash()      { curl -fsS -u "$GF_AUTH" "$GRAFANA/api/dashboards/uid/expense-tracker" | jq -e '.dashboard.panels | length >= 2'; }
gf_ds()        { curl -fsS -u "$GF_AUTH" "$GRAFANA/api/datasources" | jq -e '[.[].type] | contains(["prometheus","loki"])'; }

retry "prometheus scrapes app (up == 1)"      prom_up
retry "prometheus has http_requests_total"    prom_metrics
retry "loki has INFO logs from the app"       loki_logs
retry "loki has WARNING logs from the app"    loki_warn
retry "loki has ERROR logs from the app"      loki_err
retry "grafana dashboard provisioned"         gf_dash
retry "grafana data sources provisioned"      gf_ds

echo "All end-to-end checks passed."
