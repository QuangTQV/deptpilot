"""Generate the provisioned Grafana dashboards (spec 4.10) as JSON.

Run ``python scripts/gen_dashboards.py``; the output in deploy/grafana/dashboards is
committed, so Grafana needs no manual setup. Edit the panels here, not in the UI.
"""

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "deploy" / "grafana" / "dashboards"
DS = {"type": "prometheus", "uid": "prometheus"}


def panel(
    pid: int,
    title: str,
    exprs: list[tuple[str, str]],
    x: int,
    y: int,
    kind: str = "timeseries",
    unit: str = "short",
    w: int = 12,
    h: int = 8,
) -> dict:
    return {
        "id": pid,
        "type": kind,
        "title": title,
        "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}},
        "targets": [
            {"refId": chr(65 + i), "datasource": DS, "expr": e, "legendFormat": legend}
            for i, (e, legend) in enumerate(exprs)
        ],
    }


def dashboard(uid: str, title: str, panels: list[dict]) -> dict:
    return {
        "uid": uid,
        "title": title,
        "schemaVersion": 39,
        "version": 1,
        "editable": False,
        "time": {"from": "now-6h", "to": "now"},
        "refresh": "30s",
        "tags": ["deptpilot"],
        "panels": panels,
    }


def q(fn: str, metric: str, by: str = "") -> str:
    """histogram quantile over 5m for a ``*_seconds`` histogram."""
    group = f"le{', ' + by if by else ''}"
    return f"histogram_quantile({fn}, sum by ({group}) (rate({metric}_bucket[5m])))"


RED = dashboard(
    "dp-api",
    "DeptPilot · API (RED)",
    [
        panel(
            1,
            "Requests / s by route",
            [("sum by (route) (rate(http_requests_total[5m]))", "{{route}}")],
            0,
            0,
            unit="reqps",
        ),
        panel(
            2,
            "5xx error ratio",
            [
                (
                    'sum(rate(http_requests_total{status=~"5.."}[5m])) / '
                    "clamp_min(sum(rate(http_requests_total[5m])), 1e-9)",
                    "5xx",
                )
            ],
            12,
            0,
            unit="percentunit",
        ),
        panel(
            3,
            "Latency p50 / p95 by route",
            [
                (q("0.5", "http_request_duration_seconds", "route"), "p50 {{route}}"),
                (q("0.95", "http_request_duration_seconds", "route"), "p95 {{route}}"),
            ],
            0,
            8,
            unit="s",
            w=24,
        ),
    ],
)

LLM = dashboard(
    "dp-llm",
    "DeptPilot · LLM",
    [
        panel(
            1,
            "LLM latency p50 / p95 by task",
            [
                (q("0.5", "llm_latency_seconds", "task"), "p50 {{task}}"),
                (q("0.95", "llm_latency_seconds", "task"), "p95 {{task}}"),
            ],
            0,
            0,
            unit="s",
        ),
        panel(
            2,
            "LLM calls / min by status",
            [("sum by (task, status) (rate(llm_requests_total[5m])) * 60", "{{task}} {{status}}")],
            12,
            0,
        ),
        panel(
            3,
            "Tokens / min by model and direction",
            [
                (
                    "sum by (model, direction) (rate(llm_tokens_total[5m])) * 60",
                    "{{model}} {{direction}}",
                )
            ],
            0,
            8,
        ),
        panel(
            4,
            "Estimated cost (USD, range) by model",
            [("sum by (model) (increase(llm_cost_usd_total[$__range]))", "{{model}}")],
            12,
            8,
            kind="stat",
            unit="currencyUSD",
        ),
    ],
)

AGENT = dashboard(
    "dp-agent",
    "DeptPilot · Agent & approvals",
    [
        panel(
            1,
            "Agent steps per job (p50 / p95)",
            [(q("0.5", "agent_steps"), "p50"), (q("0.95", "agent_steps"), "p95")],
            0,
            0,
        ),
        panel(
            2,
            "Tool calls / min by status",
            [("sum by (tool, status) (rate(tool_calls_total[5m])) * 60", "{{tool}} {{status}}")],
            12,
            0,
        ),
        panel(3, "Pending approvals", [("max(approvals_pending)", "pending")], 0, 8, kind="stat", w=6),
        panel(
            4,
            "Oldest pending approval",
            [("max(approvals_oldest_pending_seconds)", "age")],
            6,
            8,
            kind="stat",
            unit="s",
            w=6,
        ),
        panel(5, "Queue depth", [("max(queue_depth)", "queued jobs")], 12, 8, w=12),
        panel(
            6,
            "Approval transitions / min",
            [("sum by (status) (rate(approvals_total[5m])) * 60", "{{status}}")],
            0,
            16,
            w=24,
        ),
    ],
)

BUSINESS = dashboard(
    "dp-business",
    "DeptPilot · Business",
    [
        panel(
            1, "Invoices by status", [("max by (status) (invoices_by_status)", "{{status}}")], 0, 0, kind="bargauge"
        ),
        panel(
            2,
            "Invoices processed / h by result",
            [("sum by (status) (increase(invoice_processed_total[1h]))", "{{status}}")],
            12,
            0,
        ),
        panel(3, "Drafts by status", [("max by (status) (drafts_by_status)", "{{status}}")], 0, 8, kind="bargauge"),
        panel(
            4,
            "Draft validations / h by result",
            [("sum by (result) (increase(draft_validation_total[1h]))", "{{result}}")],
            12,
            8,
        ),
    ],
)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for board in (RED, LLM, AGENT, BUSINESS):
        path = OUT / f"{board['uid']}.json"
        path.write_text(json.dumps(board, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote {path.name}")


if __name__ == "__main__":
    main()
