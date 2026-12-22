"""M5 acceptance: brand rules with positions, draft workflow with hash-bound approval,
department scoping, scheduled publishing to the sandbox, CSV guards, narrative post-check."""

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from app.db.session import get_sessionmaker
from app.llm.gateway import GatewayConfig, LLMGateway, ProviderEntry
from app.llm.providers.fake import FakeProvider, text_reply
from app.modules.marketing import analytics, brand, service
from app.modules.marketing.models import ContentDraft, SandboxPost
from tests.conftest import login

CLEAN = "DeptPilot giúp phòng ban làm việc gọn hơn. #DeptPilot"


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def codes(body: str, channel: str = "facebook") -> list[str]:
    return [v.code for v in brand.validate(body, channel)]


# ---------------------------------------------------------------- brand rules


def test_clean_post_passes() -> None:
    assert codes(CLEAN) == []


def test_banned_phrase_is_found_without_accents_and_with_position() -> None:
    body = "DeptPilot la giai phap TOT NHAT cho ban."
    found = [v for v in brand.validate(body, "facebook") if v.code == "BANNED_PHRASE"]
    assert found
    assert body[found[0].start : found[0].end].lower() == "tot nhat"


def test_product_casing_claim_disclaimer_and_footer() -> None:
    assert "PRODUCT_CASING" in codes("deptpilot ra mắt bản mới")
    assert "MISSING_DISCLAIMER" in codes("DeptPilot giúp tiết kiệm 30% thời gian")
    ok = (
        "DeptPilot giúp tiết kiệm 30% thời gian. Kết quả có thể khác nhau tuỳ theo từng trường hợp."
    )
    assert "MISSING_DISCLAIMER" not in codes(ok)
    assert "MISSING_FOOTER" in codes("DeptPilot bản tin tháng", "email")
    assert "MISSING_FOOTER" not in codes("DeptPilot bản tin\nHủy đăng ký nhận tin", "email")


def test_length_hashtag_and_emoji_limits() -> None:
    assert "TOO_LONG" in codes("DeptPilot " + "a" * 1600)
    assert "TOO_MANY_HASHTAGS" in codes("DeptPilot #a #b #c #d #e #f")
    assert "TOO_MANY_EMOJIS" in codes("DeptPilot 😀😀😀", "linkedin")
    assert "UNKNOWN_CHANNEL" in codes(CLEAN, "tiktok")


# ---------------------------------------------------------------- workflow over HTTP


def _draft(client, body: str = CLEAN) -> dict:  # type: ignore[no-untyped-def]
    response = client.post(
        "/marketing/drafts", json={"channel": "facebook", "title": "Ra mắt", "body": body}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _confirm(client, approval: dict) -> dict:  # type: ignore[no-untyped-def]
    assert approval["status"] == "pending_confirmation", approval
    done = client.post(f"/approvals/{approval['approval_id']}/approve")
    assert done.status_code == 200, done.text
    return done.json()


def test_full_workflow_and_sandbox_publish(client, make_user) -> None:  # type: ignore[no-untyped-def]
    make_user("MARKETING", "staff", "writer@example.com")
    make_user("MARKETING", "manager", "boss@example.com")

    login(client, "writer@example.com")
    draft = _draft(client)
    assert draft["violations"] == []
    _confirm(
        client,
        client.post(
            f"/marketing/drafts/{draft['id']}/submit", json={"body_hash": draft["body_hash"]}
        ).json(),
    )

    login(client, "boss@example.com")
    _confirm(
        client,
        client.post(
            f"/marketing/drafts/{draft['id']}/approve", json={"body_hash": draft["body_hash"]}
        ).json(),
    )
    when = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    _confirm(
        client,
        client.post(f"/marketing/drafts/{draft['id']}/schedule", json={"publish_at": when}).json(),
    )
    assert client.get(f"/marketing/drafts/{draft['id']}").json()["status"] == "scheduled"

    published = run(service.publish_due(datetime.now(UTC) + timedelta(hours=2)))
    assert len(published) == 1
    feed = client.get("/marketing/feed").json()
    assert [p["body"] for p in feed] == [CLEAN]
    # Idempotent: a second beat tick publishes nothing more.
    assert run(service.publish_due(datetime.now(UTC) + timedelta(hours=3))) == []


def test_self_approval_is_refused(client, make_user) -> None:  # type: ignore[no-untyped-def]
    make_user("MARKETING", "manager", "solo@example.com")
    login(client, "solo@example.com")
    draft = _draft(client)
    _confirm(
        client,
        client.post(
            f"/marketing/drafts/{draft['id']}/submit", json={"body_hash": draft["body_hash"]}
        ).json(),
    )
    response = client.post(
        f"/marketing/drafts/{draft['id']}/approve", json={"body_hash": draft["body_hash"]}
    )
    assert response.status_code in (403, 409)
    assert client.get(f"/marketing/drafts/{draft['id']}").json()["status"] == "submitted"


def test_stale_hash_and_edit_after_approval(client, make_user) -> None:  # type: ignore[no-untyped-def]
    writer = make_user("MARKETING", "staff", "w2@example.com")
    boss = make_user("MARKETING", "manager", "b2@example.com")
    login(client, "w2@example.com")
    draft = _draft(client)
    stale = draft["body_hash"]
    _confirm(
        client,
        client.post(f"/marketing/drafts/{draft['id']}/submit", json={"body_hash": stale}).json(),
    )

    # A manager approving a body they did not see (wrong hash) is refused.
    login(client, "b2@example.com")
    wrong = client.post(f"/marketing/drafts/{draft['id']}/approve", json={"body_hash": "0" * 64})
    assert wrong.status_code == 409
    _confirm(
        client,
        client.post(f"/marketing/drafts/{draft['id']}/approve", json={"body_hash": stale}).json(),
    )

    # The author edits after approval: approval is cleared, status back to draft.
    edited = run(service.edit(_uuid(draft["id"]), writer, CLEAN + " Thêm câu."))
    assert edited.status == "draft"
    assert edited.approved_body_hash is None
    with pytest.raises(service.DraftError):
        run(service.schedule(_uuid(draft["id"]), boss, datetime.now(UTC) + timedelta(hours=1)))


def test_tampered_scheduled_post_is_withheld(client, make_user) -> None:  # type: ignore[no-untyped-def]
    writer = make_user("MARKETING", "staff", "w3@example.com")
    boss = make_user("MARKETING", "manager", "b3@example.com")
    draft = run(service.create(writer, "facebook", "t", CLEAN))
    h = service.body_hash(CLEAN)
    run(service.submit(draft.id, writer, h))
    run(service.decide(draft.id, boss, h, approve=True))
    run(service.schedule(draft.id, boss, datetime.now(UTC) + timedelta(hours=1)))

    async def tamper() -> None:  # direct DB change, bypassing the service
        async with get_sessionmaker()() as session, session.begin():
            row = await session.get(ContentDraft, draft.id)
            assert row is not None
            row.body = CLEAN + " sửa lén"

    run(tamper())
    assert run(service.publish_due(datetime.now(UTC) + timedelta(hours=2))) == []

    async def feed() -> list[SandboxPost]:
        async with get_sessionmaker()() as session:
            return list((await session.scalars(select(SandboxPost))).all())

    assert run(feed()) == []


def test_other_departments_cannot_see_drafts(client, make_user) -> None:  # type: ignore[no-untyped-def]
    make_user("MARKETING", "staff", "w4@example.com")
    make_user("HR", "staff", "hr4@example.com")
    make_user("ACCOUNTING", "manager", "acc4@example.com")
    login(client, "w4@example.com")
    draft = _draft(client)
    for email in ("hr4@example.com", "acc4@example.com"):
        login(client, email)
        assert client.get("/marketing/drafts").status_code == 403
        assert client.get(f"/marketing/drafts/{draft['id']}").status_code in (403, 404)
        assert client.get("/marketing/feed").status_code == 403


# ---------------------------------------------------------------- campaign CSV + narrative

HEADER = "campaign,channel,date,impressions,clicks,cost,conversions,revenue\n"


def _csv(rows: list[str]) -> bytes:
    return (HEADER + "\n".join(rows) + "\n").encode()


def _rows() -> list[str]:
    out = []
    start = datetime(2026, 11, 1)
    for i in range(20):
        day = (start + timedelta(days=i)).date().isoformat()
        out.append(f"Tet,facebook,{day},{1000 + i * 10},{50 + i},{200000 + i * 1000},{5},{900000}")
        out.append(f"B2B,linkedin,{day},{500},{20},{300000},{2},{400000}")
    return out


def test_csv_formula_and_bad_values_are_rejected() -> None:
    with pytest.raises(analytics.CsvError):
        analytics.parse_csv(_csv(['=HYPERLINK("x"),facebook,2026-11-01,1,1,1,1,1']))
    with pytest.raises(analytics.CsvError):
        analytics.parse_csv(_csv(["Tet,facebook,2026-11-01,-5,1,1,1,1"]))
    with pytest.raises(analytics.CsvError):
        analytics.parse_csv(b"campaign,channel\nTet,facebook\n")


def test_upload_endpoint_rejects_injection_and_stores_rows(client, make_user) -> None:  # type: ignore[no-untyped-def]
    make_user("MARKETING", "staff", "w5@example.com")
    login(client, "w5@example.com")
    bad = client.post(
        "/marketing/campaigns",
        files={"file": ("c.csv", _csv(["@SUM(1),facebook,2026-11-01,1,1,1,1,1"]))},
    )
    assert bad.status_code == 422
    good = client.post("/marketing/campaigns", files={"file": ("c.csv", _csv(_rows()))})
    assert good.status_code == 201, good.text
    assert good.json()["rows"] == 40


def _gateway(provider: FakeProvider) -> LLMGateway:
    return LLMGateway(
        {"fake": ProviderEntry("fake", provider, True, "fake")},
        GatewayConfig(tasks={"report_narrative": ["fake"]}),
    )


def test_narrative_uses_report_numbers_and_rejects_invented_ones() -> None:
    report = analytics.analyse(analytics.parse_csv(_csv(_rows()))).as_json()
    text, source = run(analytics.narrative(report, _gateway(FakeProvider())))
    assert source == "model"
    assert analytics.unsupported_numbers(text, report) == []

    liar = FakeProvider([text_reply("Doanh thu tăng 987.654.321 đồng, ROAS 42.")])
    text, source = run(analytics.narrative(report, _gateway(liar)))
    assert source == "template"
    assert "987.654.321" not in text


def _uuid(value: str):  # type: ignore[no-untyped-def]
    import uuid

    return uuid.UUID(value)


def test_draft_list_is_keyset_paginated(client, make_user) -> None:  # type: ignore[no-untyped-def]
    make_user("MARKETING", "staff", "pager@example.com")
    login(client, "pager@example.com")
    made = [_draft(client, f"{CLEAN} {i}")["id"] for i in range(3)]
    first = client.get("/marketing/drafts", params={"limit": 2}).json()
    # Newest first, by creation time (not by the random UUID).
    assert [d["id"] for d in first["items"]] == [made[2], made[1]]
    assert len(first["items"]) == 2 and first["next_cursor"]
    rest = client.get(
        "/marketing/drafts", params={"limit": 2, "before": first["next_cursor"]}
    ).json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    ids = {d["id"] for d in first["items"]} | {d["id"] for d in rest["items"]}
    assert len(ids) == 3
