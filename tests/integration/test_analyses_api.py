"""ANA: tạo phân tích, worker chạy Master Director, đọc báo cáo và cách ly tenant."""

from __future__ import annotations

from app.worker import run_once

from tests.conftest import auth_header


async def _create_analysis(client, token: str, **overrides):
    payload = {
        "mode": "video_public",
        "video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "data_mode": "mock",
    }
    payload.update(overrides)
    return await client.post("/api/v1/analyses", json=payload, headers=auth_header(token))


async def _register(client, email: str, workspace: str) -> str:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "MatKhauRatManh123", "workspace_name": workspace},
    )
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


async def test_analysis_runs_all_ten_agents_and_produces_report(client) -> None:
    token = await _register(client, "owner@example.com", "Workspace A")

    created = await _create_analysis(client, token)
    assert created.status_code == 202, created.text
    body = created.json()
    assert body["status"] == "queued"
    assert body["data_mode"] == "mock"

    processed = await run_once("test-worker")
    assert processed >= 1

    detail = await client.get(f"/api/v1/analyses/{body['id']}", headers=auth_header(token))
    assert detail.status_code == 200, detail.text
    data = detail.json()
    assert data["analysis"]["status"] == "completed"
    assert data["analysis"]["partial"] is False
    assert data["analysis"]["summary"]["agents_succeeded"] == 10
    assert len(data["artifacts"]) == 10
    assert data["evidence_count"] >= 2
    assert all(run["status"] == "succeeded" for run in data["runs"])
    assert {run["agent_key"] for run in data["runs"]} == {
        "video_intelligence",
        "hook_analyst",
        "retention_analyst",
        "viral_title",
        "seo_specialist",
        "thumbnail_expert",
        "cta_engagement",
        "analytics_detective",
        "competitor_intelligence",
        "content_strategist",
    }

    report = await client.get(f"/api/v1/analyses/{body['id']}/report", headers=auth_header(token))
    assert report.status_code == 200, report.text
    content = report.json()
    assert content["report"]["watermark"] == "mock"
    assert "DỮ LIỆU MOCK" in content["markdown"]
    assert "Retention Analyst" in content["markdown"]
    assert "Giới hạn và dữ liệu còn thiếu" in content["markdown"]


async def test_every_finding_has_evidence_ref(client) -> None:
    token = await _register(client, "evidence@example.com", "Workspace Evidence")
    created = await _create_analysis(client, token)
    await run_once("test-worker")

    detail = await client.get(f"/api/v1/analyses/{created.json()['id']}", headers=auth_header(token))
    for artifact in detail.json()["artifacts"]:
        payload = artifact["payload"]
        assert payload["findings"]
        for finding in payload["findings"]:
            assert finding["evidence_refs"]
            assert 0.0 <= finding["confidence"] <= 1.0
        assert artifact["data_mode"] == "mock"


async def test_history_lists_only_own_analyses_and_is_ordered(client) -> None:
    token = await _register(client, "history@example.com", "Workspace History")
    first = await _create_analysis(client, token)
    second = await _create_analysis(client, token, video_url="https://youtu.be/aaaaaaaaaaa")
    assert first.status_code == 202 and second.status_code == 202

    history = await client.get("/api/v1/analyses?limit=10", headers=auth_header(token))
    assert history.status_code == 200
    ids = [item["id"] for item in history.json()]
    assert ids[0] == second.json()["id"], "mới nhất phải đứng đầu"


async def test_other_tenant_cannot_read_or_cancel_analysis(client) -> None:
    token_a = await _register(client, "a@example.com", "Tenant A")
    token_b = await _register(client, "b@example.com", "Tenant B")
    created = await _create_analysis(client, token_a)
    analysis_id = created.json()["id"]

    read = await client.get(f"/api/v1/analyses/{analysis_id}", headers=auth_header(token_b))
    assert read.status_code == 404

    cancel = await client.post(f"/api/v1/analyses/{analysis_id}/cancel", headers=auth_header(token_b))
    assert cancel.status_code == 404

    report = await client.get(f"/api/v1/analyses/{analysis_id}/report", headers=auth_header(token_b))
    assert report.status_code == 404

    own = await client.get("/api/v1/analyses", headers=auth_header(token_b))
    assert own.json() == []


async def test_live_mode_requires_server_keys(client) -> None:
    token = await _register(client, "live@example.com", "Workspace Live")
    response = await _create_analysis(client, token, data_mode="live")
    assert response.status_code == 422
    assert "YOUTUBE_API_KEY" in response.text or "live" in response.text.lower()


async def test_cancel_queued_analysis(client) -> None:
    token = await _register(client, "cancel@example.com", "Workspace Cancel")
    created = await _create_analysis(client, token)
    analysis_id = created.json()["id"]

    cancelled = await client.post(f"/api/v1/analyses/{analysis_id}/cancel", headers=auth_header(token))
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    again = await client.post(f"/api/v1/analyses/{analysis_id}/cancel", headers=auth_header(token))
    assert again.status_code == 409


async def test_agent_catalog_lists_ten_agents_in_order(client) -> None:
    token = await _register(client, "catalog@example.com", "Workspace Catalog")
    response = await client.get("/api/v1/agents", headers=auth_header(token))
    assert response.status_code == 200
    items = response.json()
    assert len(items) == 10
    assert [item["order"] for item in items] == list(range(1, 11))
    assert items[0]["key"] == "video_intelligence"
    assert items[-1]["key"] == "content_strategist"


async def test_invalid_agent_key_fails_analysis_with_code(client) -> None:
    token = await _register(client, "invalid@example.com", "Workspace Invalid")
    created = await _create_analysis(client, token, agents=["khong_ton_tai"])
    assert created.status_code == 202

    await run_once("test-worker")
    detail = await client.get(f"/api/v1/analyses/{created.json()['id']}", headers=auth_header(token))
    analysis = detail.json()["analysis"]
    assert analysis["status"] == "failed"
    assert analysis["error_code"] == "INVALID_AGENTS"


async def test_viewer_role_cannot_create_analysis(client) -> None:
    owner = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner3@example.com",
            "password": "MatKhauRatManh123",
            "workspace_name": "Workspace Roles",
        },
    )
    assert owner.status_code == 201, owner.text
    owner_body = owner.json()
    owner_headers = auth_header(owner_body["access_token"])

    invitation = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": "viewer3@example.com", "role": "viewer"},
        headers=owner_headers,
    )
    assert invitation.status_code == 201, invitation.text

    viewer = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "viewer3@example.com",
            "password": "MatKhauRatManh123",
            "workspace_name": "Workspace Viewer",
        },
    )
    assert viewer.status_code == 201, viewer.text

    accepted = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": invitation.json()["token"]},
        headers=auth_header(viewer.json()["access_token"]),
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["role"] == "viewer"

    login = await client.post(
        "/api/v1/auth/login",
        json={
            "email": "viewer3@example.com",
            "password": "MatKhauRatManh123",
            "tenant_id": owner_body["tenant_id"],
        },
    )
    assert login.status_code == 200, login.text

    response = await _create_analysis(client, login.json()["access_token"])
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


async def test_unauthenticated_requests_are_rejected(client) -> None:
    assert (await client.get("/api/v1/analyses")).status_code == 401
    assert (await client.get("/api/v1/agents")).status_code == 401


async def test_missing_report_file_returns_503_not_empty_markdown(client) -> None:
    """Báo cáo đã ghi nhưng mất file trong storage: phải trả 503, không trả markdown rỗng."""
    from pathlib import Path

    from app.core.config import get_settings

    token = await _register(client, "storage@example.com", "Workspace Storage")
    created = await _create_analysis(client, token)
    assert created.status_code == 202, created.text
    analysis_id = created.json()["id"]
    await run_once("test-worker")

    storage_dir = Path(get_settings().STORAGE_LOCAL_DIR)
    files = list(storage_dir.rglob("*.md"))
    assert files, f"không thấy file báo cáo trong {storage_dir}"
    for path in files:
        path.unlink()

    response = await client.get(f"/api/v1/analyses/{analysis_id}/report", headers=auth_header(token))
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "STORAGE_UNAVAILABLE"
