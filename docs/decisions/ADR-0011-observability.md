# ADR-0011: Observability stack

## Decisions
- **Metrics from two places.** The API serves `/metrics`. The worker's metrics (LLM calls, agent steps, tool calls, invoices processed) are produced in Celery prefork children, so they use `PROMETHEUS_MULTIPROC_DIR` and the worker's main process serves them on port 9101 (internal network only).
- **State gauges are read from the database at scrape time** (`queue_depth`, pending approvals and the oldest one's age, invoices and drafts by status). Counting with inc/dec across API and worker processes drifted; a `count(*)` on scrape is always right and cheap at this scale.
- **`/metrics` needs a bearer token** (`METRICS_TOKEN`) when set, because the API port is published on the host. Prometheus reads it from a file written at container start.
- **Dashboards are generated** by `scripts/gen_dashboards.py` and provisioned read-only, so they live in git. Alerts are Grafana-managed rules in `deploy/grafana/provisioning/alerting/alerts.yml`.
- **Logs**: Grafana Alloy tails the containers of this Compose project through the Docker socket and ships them to Loki. Only `service` and `level` become labels; `request_id` stays in the line and a Loki derived field links to all lines of that request.
- **Security suite as an eval area** re-runs the security-relevant pytest cases on a fresh database and counts skips as failures.

## Consequences
The Docker socket mount is a documented risk (threat model). Grafana and Prometheus bind to `127.0.0.1` and are not meant to be exposed without SSO.
