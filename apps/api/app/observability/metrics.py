"""Prometheus metrics (spec 4.10). Labels are low-cardinality: never user ids or raw paths."""

from prometheus_client import Counter, Gauge, Histogram

http_requests_total = Counter("http_requests_total", "HTTP requests", ["route", "method", "status"])
http_request_duration_seconds = Histogram(
    "http_request_duration_seconds", "HTTP request duration", ["route"]
)
llm_requests_total = Counter(
    "llm_requests_total", "LLM calls", ["provider", "model", "task", "status"]
)
llm_tokens_total = Counter("llm_tokens_total", "LLM tokens", ["direction", "model"])
llm_cost_usd_total = Counter("llm_cost_usd_total", "Estimated LLM cost (USD)", ["model"])
llm_latency_seconds = Histogram("llm_latency_seconds", "LLM call latency", ["task"])
agent_steps = Histogram(
    "agent_steps", "Agent loop steps per job", ["task"], buckets=(1, 2, 3, 4, 5, 6, 8, 12)
)
tool_calls_total = Counter("tool_calls_total", "Tool calls", ["tool", "status"])
approvals_total = Counter("approvals_total", "Approval transitions", ["status"])
queue_depth = Gauge(
    "queue_depth", "Agent jobs waiting in the queue", multiprocess_mode="livemostrecent"
)
approvals_pending = Gauge(
    "approvals_pending", "Approvals waiting for a decision", multiprocess_mode="livemostrecent"
)
approvals_oldest_pending_seconds = Gauge(
    "approvals_oldest_pending_seconds",
    "Age of the oldest pending approval",
    multiprocess_mode="livemostrecent",
)
invoices_by_status = Gauge(
    "invoices_by_status", "Invoices per status", ["status"], multiprocess_mode="livemostrecent"
)
drafts_by_status = Gauge(
    "drafts_by_status", "Content drafts per status", ["status"], multiprocess_mode="livemostrecent"
)
invoice_processed_total = Counter("invoice_processed_total", "Invoices processed", ["status"])
draft_validation_total = Counter("draft_validation_total", "Draft validations", ["result"])
po_match_total = Counter("po_match_total", "Invoice to order comparisons", ["result"])
