"""Phân quyền theo role và các bất biến của workspace."""

from __future__ import annotations

import pytest

from tests.conftest import auth_header

pytestmark = pytest.mark.asyncio
PASSWORD = "MatKhauRatManh123"


async def _register(client, email: str, workspace: str) -> dict:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "workspace_name": workspace},
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _login(client, email: str, tenant_id: str | None = None) -> dict:
    payload: dict[str, object] = {"email": email, "password": PASSWORD}
    if tenant_id:
        payload["tenant_id"] = tenant_id
    response = await client.post("/api/v1/auth/login", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


async def _add_member(client, owner: dict, email: str, role: str) -> dict:
    invitation = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": email, "role": role},
        headers=auth_header(owner["access_token"]),
    )
    assert invitation.status_code == 201, invitation.text
    member = await _register(client, email, f"Workspace của {email}")
    accepted = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": invitation.json()["token"]},
        headers=auth_header(member["access_token"]),
    )
    assert accepted.status_code == 200, accepted.text
    return await _login(client, email, owner["tenant_id"])


async def test_viewer_read_only(client):
    owner = await _register(client, "owner@rbac.example.com", "Workspace RBAC")
    viewer = await _add_member(client, owner, "viewer@rbac.example.com", "viewer")
    headers = auth_header(viewer["access_token"])

    assert (await client.get("/api/v1/tenants/current/members", headers=headers)).status_code == 200
    assert (
        await client.post(
            "/api/v1/tenants/current/invitations",
            json={"email": "x@rbac.example.com", "role": "viewer"},
            headers=headers,
        )
    ).status_code == 403
    assert (
        await client.patch("/api/v1/tenants/current", json={"name": "Đổi"}, headers=headers)
    ).status_code == 403


async def test_role_change_invalidates_existing_token(client):
    owner = await _register(client, "owner2@rbac.example.com", "Workspace RBAC 2")
    viewer = await _add_member(client, owner, "viewer2@rbac.example.com", "viewer")
    old_token = viewer["access_token"]

    members = await client.get("/api/v1/tenants/current/members", headers=auth_header(owner["access_token"]))
    viewer_membership = next(m for m in members.json() if m["email"] == "viewer2@rbac.example.com")
    promoted = await client.patch(
        f"/api/v1/tenants/current/members/{viewer_membership['id']}",
        json={"role": "admin"},
        headers=auth_header(owner["access_token"]),
    )
    assert promoted.status_code == 200

    stale = await client.get("/api/v1/tenants/current/members", headers=auth_header(old_token))
    assert stale.status_code == 401
    assert stale.json()["error"]["code"] == "TOKEN_STALE"

    admin = await _login(client, "viewer2@rbac.example.com", owner["tenant_id"])
    assert admin["role"] == "admin"
    assert (
        await client.post(
            "/api/v1/tenants/current/invitations",
            json={"email": "y@rbac.example.com", "role": "viewer"},
            headers=auth_header(admin["access_token"]),
        )
    ).status_code == 201


async def test_member_removal_revokes_access(client):
    owner = await _register(client, "owner3@rbac.example.com", "Workspace RBAC 3")
    admin = await _add_member(client, owner, "admin3@rbac.example.com", "admin")

    members = await client.get("/api/v1/tenants/current/members", headers=auth_header(owner["access_token"]))
    target = next(m for m in members.json() if m["email"] == "admin3@rbac.example.com")
    removed = await client.delete(
        f"/api/v1/tenants/current/members/{target['id']}",
        headers=auth_header(owner["access_token"]),
    )
    assert removed.status_code == 200

    blocked = await client.get("/api/v1/tenants/current/members", headers=auth_header(admin["access_token"]))
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "MEMBERSHIP_INACTIVE"


async def test_cannot_remove_last_owner(client):
    owner = await _register(client, "owner4@rbac.example.com", "Workspace RBAC 4")
    members = await client.get("/api/v1/tenants/current/members", headers=auth_header(owner["access_token"]))
    own = members.json()[0]
    response = await client.delete(
        f"/api/v1/tenants/current/members/{own['id']}", headers=auth_header(owner["access_token"])
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "LAST_OWNER"


async def test_revoked_invitation_cannot_be_used(client):
    owner = await _register(client, "owner5@rbac.example.com", "Workspace RBAC 5")
    invitation = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": "late@rbac.example.com", "role": "viewer"},
        headers=auth_header(owner["access_token"]),
    )
    invitation_id = invitation.json()["id"]
    token = invitation.json()["token"]

    revoked = await client.delete(
        f"/api/v1/tenants/current/invitations/{invitation_id}",
        headers=auth_header(owner["access_token"]),
    )
    assert revoked.status_code == 200

    late = await _register(client, "late@rbac.example.com", "Workspace Late")
    response = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": token},
        headers=auth_header(late["access_token"]),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVITATION_NOT_PENDING"


async def test_cannot_invite_with_owner_role(client):
    owner = await _register(client, "owner6@rbac.example.com", "Workspace RBAC 6")
    response = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": "boss@rbac.example.com", "role": "owner"},
        headers=auth_header(owner["access_token"]),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ROLE_NOT_INVITABLE"


async def test_tenant_id_in_body_cannot_retarget_request(client):
    a = await _register(client, "a@rbac.example.com", "Workspace A RBAC")
    b = await _register(client, "b@rbac.example.com", "Workspace B RBAC")

    response = await client.patch(
        "/api/v1/tenants/current",
        json={"name": "Tenant A đổi tên", "tenant_id": b["tenant_id"]},
        headers=auth_header(a["access_token"]),
    )
    assert response.status_code == 200
    assert response.json()["id"] == a["tenant_id"]
    assert response.json()["name"] == "Tenant A đổi tên"

    tenant_b = await client.get("/api/v1/tenants/current", headers=auth_header(b["access_token"]))
    assert tenant_b.json()["name"] == "Workspace B RBAC"


async def test_me_lists_all_workspaces_of_user(client):
    """my_workspaces(): user thuộc 2 workspace vẫn thấy đủ, không lộ workspace người khác."""
    first = await _register(client, "multi@rbac.example.com", "Workspace Một")
    other = await _register(client, "owner-multi@rbac.example.com", "Workspace Hai")

    invitation = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": "multi@rbac.example.com", "role": "analyst"},
        headers=auth_header(other["access_token"]),
    )
    assert invitation.status_code == 201
    accepted = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": invitation.json()["token"]},
        headers=auth_header(first["access_token"]),
    )
    assert accepted.status_code == 200

    me = await client.get("/api/v1/auth/me", headers=auth_header(first["access_token"]))
    assert me.status_code == 200
    names = sorted(item["name"] for item in me.json()["tenants"])
    assert names == ["Workspace Hai", "Workspace Một"]

    me_other = await client.get("/api/v1/auth/me", headers=auth_header(other["access_token"]))
    assert [item["name"] for item in me_other.json()["tenants"]] == ["Workspace Hai"]
