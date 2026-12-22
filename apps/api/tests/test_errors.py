from fastapi.testclient import TestClient


def test_errors_use_the_shared_body_with_the_request_id(client: TestClient) -> None:
    response = client.get("/missing")
    assert response.status_code == 404
    body = response.json()
    assert body == {
        "error": {
            "code": "not_found",
            "message": "Not Found",
            "request_id": response.headers["x-request-id"],
        }
    }


def test_unexpected_errors_get_the_shared_body_and_the_same_request_id() -> None:
    from app.main import create_app

    app = create_app()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("internal detail")

    with TestClient(app, raise_server_exceptions=False) as c:
        response = c.get("/boom")
    assert response.status_code == 500
    body = response.json()["error"]
    assert body["code"] == "internal_error"
    assert "internal detail" not in response.text
    assert body["request_id"] == response.headers["x-request-id"]
