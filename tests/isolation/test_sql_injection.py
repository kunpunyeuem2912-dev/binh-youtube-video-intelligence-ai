"""SQL injection và giả mạo tenant context qua API thật.

Nguyên tắc kiểm chứng:
- payload injection không bao giờ tạo 5xx (lỗi DB bị rò ra) và không trả dữ liệu tenant khác;
- header/param do client tự đặt không đổi được tenant: tenant luôn lấy từ token;
- payload dài/bất thường không làm sập request.
"""

from __future__ import annotations

import pytest

from tests.conftest import auth_header

pytestmark = pytest.mark.asyncio

PASSWORD = "MatKhauRatManh123"
PAYLOADS = (
    "' OR 1=1--",
    "'; DROP TABLE tenants; --",
    "1 UNION SELECT id, email, password_hash FROM users--",
    "%27%20OR%201%3D1--",
    "\\'; SELECT pg_sleep(0); --",
    "'||(SELECT current_user)||'",
    "tenant_id'::uuid; RESET ROLE; --",
    "a" * 4096,
)


async def _register(client, email: str, workspace: str) -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "workspace_name": workspace},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("payload", PAYLOADS)
async def test_injection_in_path_param_is_rejected_without_5xx(client, payload):
    account = await _register(client, "sqli-path@example.com", "Workspace SQLi")
    response = await client.patch(
        f"/api/v1/tenants/current/members/{payload}",
        json={"role": "admin"},
        headers=auth_header(account["access_token"]),
    )
    assert response.status_code < 500, response.text
    assert response.status_code in (404, 422)


@pytest.mark.parametrize("payload", PAYLOADS)
async def test_injection_in_login_email_is_rejected_without_5xx(client, payload):
    await _register(client, "sqli-login@example.com", "Workspace SQLi Login")
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": payload, "password": PASSWORD},
    )
    assert response.status_code < 500, response.text
    assert response.status_code in (401, 422)


@pytest.mark.parametrize("payload", PAYLOADS)
async def test_injection_in_workspace_name_is_stored_as_text(client, payload):
    """Tên workspace là dữ liệu, không phải SQL: phải lưu nguyên văn và đọc lại được."""
    account = await _register(client, "sqli-name@example.com", payload[:60])
    response = await client.get("/api/v1/tenants/current", headers=auth_header(account["access_token"]))
    assert response.status_code == 200, response.text
    assert response.json()["name"] == payload[:60]


async def test_client_supplied_tenant_headers_are_ignored(client):
    """Không có cơ chế 'chọn tenant bằng header': token quyết định tenant."""
    a = await _register(client, "hdr-a@example.com", "Workspace Header A")
    b = await _register(client, "hdr-b@example.com", "Workspace Header B")

    for header_name in ("X-Tenant-ID", "X-Tenant-Id", "Tenant-Id", "X-Workspace-Id"):
        response = await client.get(
            "/api/v1/tenants/current/members",
            headers={**auth_header(a["access_token"]), header_name: b["tenant_id"]},
        )
        assert response.status_code == 200, response.text
        emails = {row["email"] for row in response.json()}
        assert emails == {"hdr-a@example.com"}, f"{header_name} đã đổi được tenant"


async def test_forged_tenant_in_path_is_not_found(client):
    a = await _register(client, "path-a@example.com", "Workspace Path A")
    b = await _register(client, "path-b@example.com", "Workspace Path B")

    response = await client.patch(
        f"/api/v1/tenants/{b['tenant_id']}/members/00000000-0000-0000-0000-000000000000",
        json={"role": "admin"},
        headers=auth_header(a["access_token"]),
    )
    assert response.status_code in (404, 405, 422)


async def test_tenant_id_inside_jwt_cannot_be_swapped(client):
    """Sửa `tid` trong token → chữ ký sai → 401, không có chuyện đọc tenant khác."""
    a = await _register(client, "jwt-a@example.com", "Workspace JWT A")
    b = await _register(client, "jwt-b@example.com", "Workspace JWT B")
    token = a["access_token"]
    head, payload, signature = token.split(".")
    tampered = f"{head}.{payload}.{'A' * len(signature)}"
    response = await client.get(
        "/api/v1/tenants/current/members",
        headers=auth_header(tampered),
    )
    assert response.status_code == 401
    assert b["tenant_id"] not in response.text


async def test_correctly_signed_token_with_foreign_tenant_is_rejected(client):
    """Token hợp lệ về chữ ký nhưng `tid` là tenant không phải thành viên → bị chặn.

    Đây là kiểm chứng quan trọng nhất: kẻ có SECRET_KEY (hoặc lỗi logic cấp token) vẫn
    không đọc được dữ liệu tenant khác, vì RLS kiểm tra membership thật trong database.
    """
    import jwt
    from app.core.config import get_settings

    a = await _register(client, "signed-a@example.com", "Workspace Signed A")
    b = await _register(client, "signed-b@example.com", "Workspace Signed B")

    settings = get_settings()
    claims = jwt.decode(a["access_token"], settings.SECRET_KEY, algorithms=["HS256"])
    claims["tid"] = b["tenant_id"]
    forged = jwt.encode(claims, settings.SECRET_KEY, algorithm="HS256")

    response = await client.get("/api/v1/tenants/current/members", headers=auth_header(forged))
    assert response.status_code == 403, response.text
    assert "signed-b@example.com" not in response.text

    detail = await client.get("/api/v1/tenants/current", headers=auth_header(forged))
    assert detail.status_code == 403, detail.text
    assert b["tenant_id"] not in detail.text
