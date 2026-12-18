"""Master Director khi agent lỗi: retry, bỏ qua agent phụ thuộc, đánh dấu partial."""

from __future__ import annotations

import uuid

from app.agents.base import AgentContext, BaseAgent
from app.ai_gateway import GatewayError, MockGateway
from app.ai_gateway.base import LLMRequest, LLMResponse
from app.core.config import Settings, get_settings
from app.db.session import ROLE_WORKER, session_scope
from app.models.analysis import Analysis
from app.orchestration.master_director import MasterDirector
from sqlalchemy import select

from tests.conftest import auth_header


class FailingGateway:
    provider = "failing"
    model = "failing-v1"

    def __init__(self, error: GatewayError) -> None:
        self.error = error
        self.calls = 0

    async def generate_json(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        raise self.error


async def _create_analysis(client, email: str) -> tuple[str, uuid.UUID, uuid.UUID]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "MatKhauRatManh123", "workspace_name": "Workspace Director"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    created = await client.post(
        "/api/v1/analyses",
        json={
            "mode": "video_public",
            "video_url": "https://youtu.be/dQw4w9WgXcQ",
            "data_mode": "mock",
        },
        headers=auth_header(body["access_token"]),
    )
    assert created.status_code == 202, created.text
    return body["access_token"], uuid.UUID(body["tenant_id"]), uuid.UUID(created.json()["id"])


async def _run_director(tenant_id: uuid.UUID, analysis_id: uuid.UUID, director: MasterDirector):
    async with session_scope(worker_tenant=tenant_id, role=ROLE_WORKER) as db:
        analysis = await db.scalar(select(Analysis).where(Analysis.id == analysis_id))
        assert analysis is not None
        return await director.run(db, analysis)


async def _runs(client, token: str, analysis_id: uuid.UUID) -> list[dict]:
    response = await client.get(f"/api/v1/analyses/{analysis_id}", headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["runs"]


async def test_retryable_failure_retries_then_skips_dependents(client) -> None:
    token, tenant_id, analysis_id = await _create_analysis(client, "retry@example.com")
    failing = FailingGateway(GatewayError("Gemini 503", code="AI_UPSTREAM_ERROR", retryable=True))

    def factory(agent: BaseAgent, ctx: AgentContext):
        if agent.spec.key == "hook_analyst":
            return failing
        return MockGateway(lambda seed: agent.mock_payload(ctx))

    director = MasterDirector(get_settings(), gateway_factory=factory)
    outcome = await _run_director(tenant_id, analysis_id, director)

    assert failing.calls == 2, "agent lỗi tạm thời phải được thử lại đúng 2 lần"
    assert "hook_analyst" in outcome.agents_failed
    assert "content_strategist" in outcome.agents_skipped, "agent phụ thuộc phải bị bỏ qua"
    assert outcome.status == "completed"
    assert outcome.partial is True

    runs = await _runs(client, token, analysis_id)
    hook_runs = [run for run in runs if run["agent_key"] == "hook_analyst"]
    assert [run["attempt"] for run in hook_runs] == [1, 2]
    assert all(run["status"] == "failed" for run in hook_runs)
    assert all(run["error_code"] == "AI_UPSTREAM_ERROR" for run in hook_runs)
    skipped = [run for run in runs if run["agent_key"] == "content_strategist"]
    assert skipped and skipped[0]["status"] == "skipped"
    assert skipped[0]["skip_reason"] == "DEPENDENCY_FAILED"


async def test_non_retryable_config_error_aborts_remaining_agents(client) -> None:
    token, tenant_id, analysis_id = await _create_analysis(client, "config@example.com")
    failing = FailingGateway(GatewayError("Thiếu GEMINI_API_KEY", code="AI_NOT_CONFIGURED"))

    def factory(agent: BaseAgent, ctx: AgentContext):
        if agent.spec.key == "video_intelligence":
            return failing
        return MockGateway(lambda seed: agent.mock_payload(ctx))

    director = MasterDirector(get_settings(), gateway_factory=factory)
    outcome = await _run_director(tenant_id, analysis_id, director)

    assert failing.calls == 1, "lỗi cấu hình không được thử lại"
    assert outcome.status == "failed"
    assert outcome.error_code == "ALL_AGENTS_FAILED"

    runs = await _runs(client, token, analysis_id)
    assert {run["status"] for run in runs} == {"failed", "skipped"}


async def test_agent_that_breaks_contract_is_recorded_as_failure(client) -> None:
    token, tenant_id, analysis_id = await _create_analysis(client, "contract@example.com")

    class BadJsonGateway:
        provider = "bad"
        model = "bad-v1"

        async def generate_json(self, request: LLMRequest) -> LLMResponse:
            return LLMResponse(
                payload={"summary": "x"},
                model="bad-v1",
                provider="bad",
                tokens_in=1,
                tokens_out=1,
                latency_ms=1,
            )

    def factory(agent: BaseAgent, ctx: AgentContext):
        if agent.spec.key == "viral_title":
            return BadJsonGateway()
        return MockGateway(lambda seed: agent.mock_payload(ctx))

    director = MasterDirector(get_settings(), gateway_factory=factory)
    outcome = await _run_director(tenant_id, analysis_id, director)

    assert "viral_title" in outcome.agents_failed
    runs = await _runs(client, token, analysis_id)
    viral = [run for run in runs if run["agent_key"] == "viral_title"]
    assert viral and viral[0]["error_code"] == "AGENT_OUTPUT_INVALID"
    assert viral[0]["error_message"]


async def test_runs_are_not_visible_to_other_tenant(client) -> None:
    token_a, _tenant_a, analysis_id = await _create_analysis(client, "owner-a@example.com")
    other = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner-b@example.com",
            "password": "MatKhauRatManh123",
            "workspace_name": "Workspace B",
        },
    )
    assert other.status_code == 201
    token_b = other.json()["access_token"]

    response = await client.get(f"/api/v1/analyses/{analysis_id}/runs", headers=auth_header(token_b))
    assert response.status_code == 404
    assert (await client.get("/api/v1/analyses", headers=auth_header(token_a))).status_code == 200


async def test_mock_data_mode_never_calls_real_provider(client) -> None:
    """AI_PROVIDER=gemini nhưng thiếu khoá: chế độ mock vẫn phải chạy bằng gateway mock."""
    token, tenant_id, analysis_id = await _create_analysis(client, "mockonly@example.com")
    settings = Settings(AI_PROVIDER="gemini", GEMINI_API_KEY="", FEATURE_MOCK_MODE=True)
    director = MasterDirector(settings)
    outcome = await _run_director(tenant_id, analysis_id, director)

    assert outcome.status == "completed"
    assert len(outcome.agents_succeeded) == 10
    runs = await _runs(client, token, analysis_id)
    assert all(run["status"] == "succeeded" for run in runs)


async def test_rerun_after_failure_continues_attempt_numbering(client) -> None:
    """Job bị thử lại: agent_runs phải nối tiếp attempt, không vi phạm unique constraint."""
    token, tenant_id, analysis_id = await _create_analysis(client, "rerun@example.com")
    director = MasterDirector(get_settings())

    failing = MasterDirector(
        get_settings(),
        gateway_factory=lambda agent, ctx: FailingGateway(
            GatewayError("hết thời gian chờ", code="AI_TIMEOUT", retryable=True)
        ),
    )
    first = await _run_director(tenant_id, analysis_id, failing)
    assert first.status == "failed"
    attempts_before = max(run["attempt"] for run in await _runs(client, token, analysis_id))

    second = await _run_director(tenant_id, analysis_id, director)
    assert second.status == "completed"
    runs = await _runs(client, token, analysis_id)
    attempts_after = max(run["attempt"] for run in runs)
    assert attempts_after > attempts_before
    keys = {(run["agent_key"], run["step_no"], run["attempt"]) for run in runs}
    assert len(keys) == len(runs), "attempt bị trùng giữa các lần chạy"


async def test_rerun_resumes_succeeded_steps_without_calling_llm(client) -> None:
    """T4-R3: chạy lại sau lỗi dùng checkpoint — không gọi lại LLM, không nhân đôi artifact."""
    token, tenant_id, analysis_id = await _create_analysis(client, "checkpoint@example.com")

    class PerAgentGateway:
        provider = "mock"
        model = "mock-v1"

        def __init__(self, agent: BaseAgent, ctx: AgentContext, *, fail: bool) -> None:
            self._inner = MockGateway(lambda seed: agent.mock_payload(ctx))
            self.fail = fail
            self.calls = 0

        async def generate_json(self, request: LLMRequest) -> LLMResponse:
            self.calls += 1
            if self.fail:
                raise GatewayError("hỏng có chủ đích", code="AI_TIMEOUT", retryable=True)
            return await self._inner.generate_json(request)

    first_gateways: dict[str, PerAgentGateway] = {}

    def first_factory(agent: BaseAgent, ctx: AgentContext):
        gateway = PerAgentGateway(agent, ctx, fail=agent.spec.key == "retention_analyst")
        first_gateways[agent.spec.key] = gateway
        return gateway

    first = await _run_director(
        tenant_id, analysis_id, MasterDirector(get_settings(), gateway_factory=first_factory)
    )
    assert "retention_analyst" in first.agents_failed
    assert {"video_intelligence", "hook_analyst"} <= set(first.agents_succeeded)

    second_gateways: dict[str, PerAgentGateway] = {}

    def second_factory(agent: BaseAgent, ctx: AgentContext):
        gateway = PerAgentGateway(agent, ctx, fail=False)
        second_gateways[agent.spec.key] = gateway
        return gateway

    second = await _run_director(
        tenant_id, analysis_id, MasterDirector(get_settings(), gateway_factory=second_factory)
    )
    assert second.status == "completed"
    assert second.partial is False
    assert len(second.agents_succeeded) == 10

    for key in first.agents_succeeded:
        assert key not in second_gateways, f"bước {key} đã xong không được tạo gateway/gọi LLM"
    assert second_gateways["retention_analyst"].calls == 1

    runs = await _runs(client, token, analysis_id)
    resumed = {run["agent_key"] for run in runs if run["resumed"]}
    assert resumed == set(first.agents_succeeded)

    detail = await client.get(f"/api/v1/analyses/{analysis_id}", headers=auth_header(token))
    artifacts = detail.json()["artifacts"]
    keys = [artifact["agent_key"] for artifact in artifacts]
    assert len(keys) == 10 and len(set(keys)) == 10, "checkpoint không được tạo artifact trùng"
    assert detail.json()["analysis"]["status"] == "completed"
