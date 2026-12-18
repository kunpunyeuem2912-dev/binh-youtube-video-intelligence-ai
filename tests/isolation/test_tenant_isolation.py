"""Cách ly tenant qua API: dữ liệu, quyền và lời mời."""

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


async def test_members_list_only_contains_own_tenant(client):
    a = await _register(client, "a@example.com", "Workspace A")
    b = await _register(client, "b@example.com", "Workspace B")

    members_a = await client.get("/api/v1/tenants/current/members", headers=auth_header(a["access_token"]))
    assert members_a.status_code == 200
    emails_a = {row["email"] for row in members_a.json()}
    assert emails_a == {"a@example.com"}

    members_b = await client.get("/api/v1/tenants/current/members", headers=auth_header(b["access_token"]))
    emails_b = {row["email"] for row in members_b.json()}
    assert emails_b == {"b@example.com"}
    assert a["tenant_id"] != b["tenant_id"]


async def test_cannot_modify_membership_of_other_tenant(client):
    a = await _register(client, "a2@example.com", "Workspace A2")
    b = await _register(client, "b2@example.com", "Workspace B2")

    members_b = await client.get("/api/v1/tenants/current/members", headers=auth_header(b["access_token"]))
    victim_membership = members_b.json()[0]["id"]

    response = await client.patch(
        f"/api/v1/tenants/current/members/{victim_membership}",
        json={"role": "viewer"},
        headers=auth_header(a["access_token"]),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "MEMBER_NOT_FOUND"


async def test_current_tenant_is_bound_to_token(client):
    a = await _register(client, "a3@example.com", "Workspace A3")
    response = await client.get("/api/v1/tenants/current", headers=auth_header(a["access_token"]))
    assert response.status_code == 200
    assert response.json()["id"] == a["tenant_id"]
    assert response.json()["name"] == "Workspace A3"


async def test_last_owner_cannot_be_demoted(client):
    a = await _register(client, "owner@example.com", "Workspace Owner")
    members = await client.get("/api/v1/tenants/current/members", headers=auth_header(a["access_token"]))
    own_membership = members.json()[0]["id"]
    response = await client.patch(
        f"/api/v1/tenants/current/members/{own_membership}",
        json={"role": "analyst"},
        headers=auth_header(a["access_token"]),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "LAST_OWNER"


async def test_invitation_flow_and_role_enforcement(client):
    owner = await _register(client, "owner2@example.com", "Workspace Mời")
    invitation = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": "invitee@example.com", "role": "analyst"},
        headers=auth_header(owner["access_token"]),
    )
    assert invitation.status_code == 201, invitation.text
    token = invitation.json()["token"]

    invitee = await _register(client, "invitee@example.com", "Workspace Riêng")
    accepted = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": token},
        headers=auth_header(invitee["access_token"]),
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["tenant_id"] == owner["tenant_id"]
    assert accepted.json()["role"] == "analyst"

    # Đăng nhập vào workspace được mời
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "invitee@example.com", "password": PASSWORD, "tenant_id": owner["tenant_id"]},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "analyst"

    # Analyst không được đổi cài đặt workspace
    forbidden = await client.patch(
        "/api/v1/tenants/current",
        json={"name": "Đổi tên"},
        headers=auth_header(login.json()["access_token"]),
    )
    assert forbidden.status_code == 403


async def test_invitation_email_mismatch_rejected(client):
    owner = await _register(client, "owner3@example.com", "Workspace Mời 2")
    invitation = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": "someone-else@example.com", "role": "viewer"},
        headers=auth_header(owner["access_token"]),
    )
    token = invitation.json()["token"]

    intruder = await _register(client, "intruder@example.com", "Workspace Kẻ Lạ")
    response = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": token},
        headers=auth_header(intruder["access_token"]),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVITATION_EMAIL_MISMATCH"


async def test_invitation_token_is_single_use(client):
    owner = await _register(client, "owner4@example.com", "Workspace Mời 3")
    invitation = await client.post(
        "/api/v1/tenants/current/invitations",
        json={"email": "once@example.com", "role": "viewer"},
        headers=auth_header(owner["access_token"]),
    )
    token = invitation.json()["token"]

    invitee = await _register(client, "once@example.com", "Workspace Once")
    first = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": token},
        headers=auth_header(invitee["access_token"]),
    )
    assert first.status_code == 200
    second = await client.post(
        "/api/v1/auth/invitations/accept",
        json={"token": token},
        headers=auth_header(invitee["access_token"]),
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] in {"INVITATION_NOT_PENDING", "ALREADY_MEMBER"}
