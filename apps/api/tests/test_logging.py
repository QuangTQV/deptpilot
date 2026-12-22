import json

import pytest
from fastapi.testclient import TestClient


def _log_lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines() if line.startswith("{")]


def test_a_request_produces_one_structured_log_line_with_its_request_id(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    response = client.get("/health", headers={"X-Request-ID": "req-0000-1111"})
    lines = [line for line in _log_lines(capsys) if line.get("event") == "http_request"]
    assert len(lines) == 1
    line = lines[0]
    assert line["request_id"] == response.headers["x-request-id"] == "req-0000-1111"
    assert line["route"] == "/health"
    assert line["method"] == "GET"
    assert line["status"] == 200
    assert isinstance(line["latency_ms"], float)
    assert {"ts", "level", "msg"} <= line.keys()


def test_S8_request_content_is_not_logged(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    canary = "CANARY-secret-salary-9999"
    client.get(f"/no-such-page/{canary}?q={canary}", headers={"X-Note": canary})
    out = capsys.readouterr().out
    assert canary not in out
    lines = [json.loads(x) for x in out.splitlines() if x.startswith("{")]
    assert any(x.get("route") == "unmatched" and x.get("status") == 404 for x in lines)


def test_unexpected_errors_log_the_type_but_not_the_message(
    client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.main import create_app

    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("CANARY-prompt-content")

    with TestClient(app, raise_server_exceptions=False) as c:
        response = c.get("/boom")
    assert response.status_code == 500
    out = capsys.readouterr().out
    assert "CANARY-prompt-content" not in out
    assert '"exc_type":"RuntimeError"' in out
