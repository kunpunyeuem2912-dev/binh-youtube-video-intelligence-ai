"""Master Director: lập kế hoạch, phân công 10 agent, kiểm tra kết quả, tổng hợp báo cáo.

Nguyên tắc:
- Mỗi bước chạy trong `agent_runs` (có attempt, lỗi, thời lượng) để kiểm toán được.
- Agent lỗi thì các agent phụ thuộc bị `skipped`, phân tích chuyển `completed` với `partial=true`.
- Không có nhánh nào tự sinh kết quả thay agent: thiếu dữ liệu thì khai `data_gaps`.
- Mọi artifact ghi kèm `data_mode`; chế độ mock luôn hiện watermark trong báo cáo.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.agents import AgentContext, BaseAgent, get_agent, ordered_agents
from app.agents.schemas import AgentOutput
from app.agents.spec import AGENTS_BY_KEY, AgentSpec
from app.ai_gateway import GatewayError, LLMGateway, MockGateway, build_gateway
from app.core.config import Settings
from app.core.errors import QuotaExceededError
from app.db.base import (
    AgentKey,
    AgentRunStatus,
    AnalysisStatus,
    DataMode,
    EvidenceSource,
    ReportFormat,
    UsageKind,
)
from app.integrations.youtube_public import (
    YouTubeError,
    YouTubeNotConfigured,
    derive_facts,
    fetch_video_metadata,
    mock_video_metadata,
    parse_video_id,
)
from app.models.analysis import AgentArtifact, AgentRun, Analysis, EvidenceItem, Report
from app.models.youtube import Video
from app.services import storage as storage_service
from app.services import usage as usage_service
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("app.director")

MAX_ATTEMPTS = 2
SUPPORTED_MODES = {"video_public"}
MODE_NOT_AVAILABLE = {
    "channel_owned": "Chế độ kênh cá nhân cần Google OAuth + YouTube Analytics (Phase 2B).",
    "competitor": "Chế độ đối thủ cần danh sách kênh đối thủ công khai (Phase 2B).",
}


@dataclass(slots=True)
class StepResult:
    agent_key: str
    status: str
    summary: str = ""
    error_code: str | None = None
    error_message: str | None = None
    confidence: float = 0.0


@dataclass(slots=True)
class DirectorOutcome:
    status: str
    partial: bool
    agents_succeeded: list[str] = field(default_factory=list)
    agents_failed: list[str] = field(default_factory=list)
    agents_skipped: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None
    report_id: uuid.UUID | None = None


class MasterDirector:
    def __init__(
        self,
        settings: Settings,
        gateway: LLMGateway | None = None,
        gateway_factory: Callable[[BaseAgent, AgentContext], LLMGateway] | None = None,
    ) -> None:
        self.settings = settings
        self._gateway = gateway
        self._gateway_factory = gateway_factory

    def _gateway_for(self, agent: BaseAgent, ctx: AgentContext) -> LLMGateway:
        if self._gateway_factory is not None:
            return self._gateway_factory(agent, ctx)
        if self._gateway is not None:
            return self._gateway
        if ctx.data_mode == DataMode.MOCK.value:
            # Phân tích mock không được gọi nhà cung cấp AI thật, kể cả khi đã cấu hình khoá.
            return MockGateway(lambda seed: agent.mock_payload(ctx))
        return build_gateway(self.settings, lambda seed: agent.mock_payload(ctx))

    def build_plan(self, agent_keys: list[str] | None = None) -> list[dict[str, Any]]:
        specs = self._select_specs(agent_keys)
        steps: list[dict[str, Any]] = []
        for index, spec in enumerate(specs, start=1):
            steps.append(
                {
                    "step_no": index,
                    "agent_key": spec.key,
                    "name_vi": spec.name_vi,
                    "role_vi": spec.role_vi,
                    "depends_on": [key for key in spec.depends_on if key in {item.key for item in specs}],
                    "max_attempts": MAX_ATTEMPTS,
                }
            )
        return steps

    @staticmethod
    def _select_specs(agent_keys: list[str] | None) -> list[AgentSpec]:
        if not agent_keys:
            return ordered_agents()
        unknown = [key for key in agent_keys if key not in AGENTS_BY_KEY]
        if unknown:
            raise ValueError(f"Agent không tồn tại: {', '.join(unknown)}")
        selected = {key: AGENTS_BY_KEY[key] for key in agent_keys}
        for spec in list(selected.values()):
            for dependency in spec.depends_on:
                if dependency in AGENTS_BY_KEY:
                    selected.setdefault(dependency, AGENTS_BY_KEY[dependency])
        return sorted(selected.values(), key=lambda spec: spec.order)

    async def run(self, db: AsyncSession, analysis: Analysis) -> DirectorOutcome:
        analysis.started_at = datetime.now(UTC)
        analysis.status = AnalysisStatus.PLANNING.value
        await db.flush()

        if analysis.mode not in SUPPORTED_MODES:
            return await self._fail(
                db,
                analysis,
                "MODE_NOT_AVAILABLE",
                MODE_NOT_AVAILABLE.get(analysis.mode, "Chế độ phân tích chưa hỗ trợ."),
            )

        requested = (analysis.params or {}).get("agents")
        try:
            plan = self.build_plan(requested)
        except ValueError as exc:
            return await self._fail(db, analysis, "INVALID_AGENTS", str(exc))

        analysis.plan = {"steps": plan, "created_at": datetime.now(UTC).isoformat(), "version": "1.0"}
        analysis.status = AnalysisStatus.RUNNING.value
        await db.flush()

        try:
            await usage_service.assert_analysis_quota(db, analysis.tenant_id, self.settings)
            if (
                await usage_service.llm_tokens_this_month(db, analysis.tenant_id)
                >= self.settings.AI_MONTHLY_TOKEN_BUDGET
            ):
                raise QuotaExceededError(
                    "Đã dùng hết ngân sách token AI trong tháng.",
                    details={"limit": self.settings.AI_MONTHLY_TOKEN_BUDGET},
                )
        except QuotaExceededError as exc:
            return await self._fail(db, analysis, "QUOTA_EXCEEDED", str(exc))

        try:
            ctx = await self._build_context(db, analysis)
        except YouTubeNotConfigured as exc:
            return await self._fail(db, analysis, exc.code, str(exc))
        except YouTubeError as exc:
            return await self._fail(db, analysis, exc.code, str(exc))
        except ValueError as exc:
            return await self._fail(db, analysis, "INVALID_VIDEO_URL", str(exc))

        results: dict[str, StepResult] = {}
        outcomes: list[StepResult] = []
        aborted: str | None = None

        for step in plan:
            spec = AGENTS_BY_KEY[step["agent_key"]]
            blocked = self._blocked_by(step, results)
            if aborted is not None:
                run = await self._start_run(db, analysis, step, attempt=1)
                run.status = AgentRunStatus.SKIPPED.value
                run.skip_reason = aborted[:64]
                run.error_code = aborted[:64]
                run.finished_at = datetime.now(UTC)
                await db.flush()
                outcomes.append(StepResult(spec.key, AgentRunStatus.SKIPPED.value, error_code=aborted))
                results[spec.key] = outcomes[-1]
                continue
            if blocked:
                run = await self._start_run(db, analysis, step, attempt=1)
                run.status = AgentRunStatus.SKIPPED.value
                run.skip_reason = "DEPENDENCY_FAILED"
                run.error_code = "DEPENDENCY_FAILED"
                run.finished_at = datetime.now(UTC)
                await db.flush()
                outcomes.append(
                    StepResult(spec.key, AgentRunStatus.SKIPPED.value, error_code="DEPENDENCY_FAILED")
                )
                results[spec.key] = outcomes[-1]
                continue

            reused = await self._reuse_completed_step(db, analysis, step, spec)
            if reused is not None:
                results[spec.key] = reused
                outcomes.append(reused)
                continue

            outcome, fatal = await self._run_step(db, analysis, step, spec, ctx, results)
            results[spec.key] = outcome
            outcomes.append(outcome)
            if fatal:
                aborted = "AI_NOT_CONFIGURED"

        await db.flush()
        report_id, summary = await self._synthesize(db, analysis, plan, outcomes, ctx)
        succeeded = [item.agent_key for item in outcomes if item.status == AgentRunStatus.SUCCEEDED.value]
        failed = [item.agent_key for item in outcomes if item.status == AgentRunStatus.FAILED.value]
        skipped = [item.agent_key for item in outcomes if item.status == AgentRunStatus.SKIPPED.value]

        analysis.summary = summary
        analysis.status = AnalysisStatus.COMPLETED.value if succeeded else AnalysisStatus.FAILED.value
        analysis.partial = bool(failed or skipped)
        analysis.finished_at = datetime.now(UTC)
        if not succeeded:
            analysis.error_code = "ALL_AGENTS_FAILED"
            analysis.error_message = "Không agent nào hoàn thành; xem chi tiết từng bước."
        await db.flush()

        await usage_service.record(
            db,
            tenant_id=analysis.tenant_id,
            kind=UsageKind.ANALYSIS_RUN,
            quantity=1,
            unit="analysis",
            analysis_id=analysis.id,
            meta={"mode": analysis.mode, "data_mode": analysis.data_mode, "agents": len(plan)},
        )

        return DirectorOutcome(
            status=analysis.status,
            partial=analysis.partial,
            agents_succeeded=succeeded,
            agents_failed=failed,
            agents_skipped=skipped,
            error_code=analysis.error_code,
            error_message=analysis.error_message,
            report_id=report_id,
        )

    async def _build_context(self, db: AsyncSession, analysis: Analysis) -> AgentContext:
        params = analysis.params or {}
        video_id = parse_video_id(str(params.get("video_url") or params.get("video_id") or ""))
        mock = analysis.data_mode == DataMode.MOCK.value

        if mock:
            video = mock_video_metadata(video_id)
        else:
            await usage_service.assert_youtube_quota(db, analysis.tenant_id, self.settings, cost=1)
            video = await fetch_video_metadata(video_id, self.settings.YOUTUBE_API_KEY)
            await usage_service.record(
                db,
                tenant_id=analysis.tenant_id,
                kind=UsageKind.YOUTUBE_UNIT,
                quantity=1,
                unit="unit",
                provider="youtube_data_api",
                analysis_id=analysis.id,
                meta={"method": "videos.list", "video_id": video_id},
            )

        facts = derive_facts(video)
        evidence = {
            "video_metadata": {
                "video_id": video["id"],
                "title": video["title"],
                "channel_title": video["channel_title"],
                "published_at": video["published_at"],
                "duration_seconds": video["duration_seconds"],
                "views": video["views"],
                "likes": video["likes"],
                "comments": video["comments"],
                "tags": video["tags"][:10],
                "source": video["source"],
            },
            "derived_metrics": {
                key: facts[key]
                for key in (
                    "engagement",
                    "like_ratio",
                    "comment_ratio",
                    "title_len",
                    "desc_len",
                    "tag_count",
                    "fmt",
                )
            },
        }

        for ref, payload in evidence.items():
            db.add(
                EvidenceItem(
                    tenant_id=analysis.tenant_id,
                    analysis_id=analysis.id,
                    source_type=(
                        EvidenceSource.YOUTUBE_DATA_API.value
                        if video["source"] == "youtube_data_api"
                        else EvidenceSource.DERIVED.value
                    ),
                    source_url=f"https://www.youtube.com/watch?v={video['id']}",
                    api_method="videos.list" if ref == "video_metadata" else None,
                    api_params={"id": video["id"], "part": "snippet,statistics,contentDetails"}
                    if ref == "video_metadata"
                    else None,
                    excerpt=f"{ref}: {video['title'][:120]}",
                    payload=payload,
                )
            )
        analysis.target_video_id = await self._ensure_video_row(db, analysis, video)
        await db.flush()

        return AgentContext(
            analysis_id=str(analysis.id),
            mode=analysis.mode,
            data_mode=analysis.data_mode,
            video=video,
            evidence=evidence,
            facts=facts,
            missing_inputs=[
                "transcript",
                "retention thật (YouTube Analytics)",
                "CTR/impressions (YouTube Analytics)",
            ],
        )

    async def _ensure_video_row(
        self, db: AsyncSession, analysis: Analysis, video: dict[str, Any]
    ) -> uuid.UUID:
        existing = await db.scalar(
            select(Video).where(Video.tenant_id == analysis.tenant_id, Video.youtube_video_id == video["id"])
        )
        if existing is not None:
            return existing.id
        row = Video(
            tenant_id=analysis.tenant_id,
            youtube_video_id=video["id"],
            title=video["title"][:300],
            description=(video.get("description") or "")[:5000] or None,
            published_at=datetime.fromisoformat(video["published_at"].replace("Z", "+00:00"))
            if video.get("published_at")
            else None,
            duration_seconds=video.get("duration_seconds"),
            tags=(video.get("tags") or [])[:30] or None,
            category_id=video.get("category_id"),
            default_language=video.get("default_audio_language"),
            thumbnail_url=video.get("thumbnail_url"),
        )
        db.add(row)
        await db.flush()
        return row.id

    @staticmethod
    def _blocked_by(step: dict[str, Any], results: dict[str, StepResult]) -> bool:
        for dependency in step["depends_on"]:
            result = results.get(dependency)
            if result is None or result.status != AgentRunStatus.SUCCEEDED.value:
                return True
        return False

    @staticmethod
    async def _next_attempt(db: AsyncSession, analysis: Analysis, step: dict[str, Any]) -> int:
        """Số attempt kế tiếp, nối tiếp dữ liệu đã ghi của các lần chạy trước."""
        previous = await db.scalar(
            select(func.max(AgentRun.attempt)).where(
                AgentRun.analysis_id == analysis.id,
                AgentRun.step_no == step["step_no"],
            )
        )
        return int(previous or 0) + 1

    async def _start_run(
        self, db: AsyncSession, analysis: Analysis, step: dict[str, Any], attempt: int
    ) -> AgentRun:
        attempt = max(attempt, await self._next_attempt(db, analysis, step))
        run = AgentRun(
            tenant_id=analysis.tenant_id,
            analysis_id=analysis.id,
            agent_key=step["agent_key"],
            step_no=step["step_no"],
            attempt=attempt,
            status=AgentRunStatus.RUNNING.value,
            started_at=datetime.now(UTC),
        )
        db.add(run)
        await db.flush()
        return run

    async def _run_step(
        self,
        db: AsyncSession,
        analysis: Analysis,
        step: dict[str, Any],
        spec: AgentSpec,
        ctx: AgentContext,
        results: dict[str, StepResult],
    ) -> tuple[StepResult, bool]:
        agent = get_agent(spec.key)
        gateway = self._gateway_for(agent, ctx)
        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            run = await self._start_run(db, analysis, step, attempt)
            started = time.monotonic()
            try:
                ctx.upstream = {
                    key: {"summary": result.summary}
                    for key, result in results.items()
                    if result.status == AgentRunStatus.SUCCEEDED.value
                }
                result = await agent.run(ctx, gateway)
            except GatewayError as exc:
                last_error = exc
                await self._finish_failed(db, run, exc.code, str(exc), started)
                if not exc.retryable:
                    return StepResult(
                        spec.key, AgentRunStatus.FAILED.value, error_code=exc.code
                    ), exc.code == "AI_NOT_CONFIGURED"
                continue
            except Exception as exc:  # noqa: BLE001 - agent lỗi phải được ghi nhận, không làm sập director
                last_error = exc
                code = getattr(exc, "code", "AGENT_ERROR")
                await self._finish_failed(db, run, str(code), str(exc), started)
                continue

            run.status = AgentRunStatus.SUCCEEDED.value
            run.tokens_in = result.tokens_in
            run.tokens_out = result.tokens_out
            run.duration_ms = result.latency_ms or int((time.monotonic() - started) * 1000)
            run.finished_at = datetime.now(UTC)
            db.add(
                AgentArtifact(
                    tenant_id=analysis.tenant_id,
                    analysis_id=analysis.id,
                    agent_run_id=run.id,
                    agent_key=spec.key,
                    data_mode=analysis.data_mode,
                    payload={"agent_key": spec.key, **result.output.model_dump()},
                    confidence_avg=result.confidence_avg,
                )
            )
            await usage_service.record(
                db,
                tenant_id=analysis.tenant_id,
                kind=UsageKind.LLM_TOKEN_IN,
                quantity=result.tokens_in,
                unit="token",
                provider=result.provider,
                model=result.model,
                analysis_id=analysis.id,
            )
            await usage_service.record(
                db,
                tenant_id=analysis.tenant_id,
                kind=UsageKind.LLM_TOKEN_OUT,
                quantity=result.tokens_out,
                unit="token",
                provider=result.provider,
                model=result.model,
                analysis_id=analysis.id,
            )
            await db.flush()
            return (
                StepResult(
                    spec.key,
                    AgentRunStatus.SUCCEEDED.value,
                    summary=result.output.summary,
                    confidence=result.confidence_avg,
                ),
                False,
            )

        code = getattr(last_error, "code", "AGENT_ERROR")
        return StepResult(
            spec.key, AgentRunStatus.FAILED.value, error_code=str(code)
        ), code == "AI_NOT_CONFIGURED"

    async def _reuse_completed_step(
        self, db: AsyncSession, analysis: Analysis, step: dict[str, Any], spec: AgentSpec
    ) -> StepResult | None:
        """Dùng lại kết quả agent đã thành công trước đó (job `analysis.run` bị thử lại).

        Không gọi lại LLM, không tạo artifact trùng; vẫn ghi một `agent_runs` mới với
        `resumed=True` để giữ dấu vết kiểm toán và số attempt liên tục.
        """
        previous = await db.scalar(
            select(AgentRun)
            .where(
                AgentRun.analysis_id == analysis.id,
                AgentRun.step_no == step["step_no"],
                AgentRun.status == AgentRunStatus.SUCCEEDED.value,
            )
            .order_by(AgentRun.finished_at.desc())
            .limit(1)
        )
        if previous is None:
            return None
        artifact = await db.scalar(select(AgentArtifact).where(AgentArtifact.agent_run_id == previous.id))
        if artifact is None:
            return None

        now = datetime.now(UTC)
        db.add(
            AgentRun(
                tenant_id=analysis.tenant_id,
                analysis_id=analysis.id,
                agent_key=spec.key,
                step_no=step["step_no"],
                attempt=await self._next_attempt(db, analysis, step),
                status=AgentRunStatus.SUCCEEDED.value,
                resumed=True,
                tokens_in=0,
                tokens_out=0,
                duration_ms=0,
                started_at=now,
                finished_at=now,
            )
        )
        await db.flush()
        logger.info(
            "director.step_resumed",
            extra={"analysis_id": str(analysis.id), "agent_key": spec.key},
        )
        return StepResult(
            spec.key,
            AgentRunStatus.SUCCEEDED.value,
            summary=str(artifact.payload.get("summary", "")),
            confidence=float(artifact.confidence_avg or 0.0),
        )

    @staticmethod
    async def _finish_failed(
        db: AsyncSession, run: AgentRun, code: str, message: str, started: float
    ) -> None:
        run.status = AgentRunStatus.FAILED.value
        run.error_code = code[:64]
        run.error_message = message[:2000]
        run.duration_ms = int((time.monotonic() - started) * 1000)
        run.finished_at = datetime.now(UTC)
        await db.flush()

    async def _synthesize(
        self,
        db: AsyncSession,
        analysis: Analysis,
        plan: list[dict[str, Any]],
        outcomes: list[StepResult],
        ctx: AgentContext,
    ) -> tuple[uuid.UUID | None, dict[str, Any]]:
        analysis.status = AnalysisStatus.SYNTHESIZING.value
        await db.flush()

        artifacts = (
            await db.scalars(
                select(AgentArtifact).where(
                    AgentArtifact.tenant_id == analysis.tenant_id,
                    AgentArtifact.analysis_id == analysis.id,
                )
            )
        ).all()
        outputs: dict[str, AgentOutput] = {
            artifact.agent_key: AgentOutput.model_validate(
                {key: value for key, value in artifact.payload.items() if key != "agent_key"}
            )
            for artifact in artifacts
        }

        actions: list[dict[str, Any]] = []
        limitations: list[str] = []
        gaps: list[str] = []
        for agent_key, output in outputs.items():
            for item in output.recommendations:
                actions.append({"agent": agent_key, **item.model_dump()})
            limitations.extend(output.limitations)
            gaps.extend(output.data_gaps)

        priority = {"cao": 0, "trung_binh": 1, "thap": 2}
        actions.sort(key=lambda item: (priority.get(item["impact"], 3), priority.get(item["effort"], 3)))
        confidence_values = [float(artifact.confidence_avg or 0.0) for artifact in artifacts]
        summary = {
            "data_mode": str(analysis.data_mode),
            "mode": str(analysis.mode),
            "agents_total": len(plan),
            "agents_succeeded": len(
                [item for item in outcomes if item.status == AgentRunStatus.SUCCEEDED.value]
            ),
            "agents_failed": len([item for item in outcomes if item.status == AgentRunStatus.FAILED.value]),
            "agents_skipped": len([item for item in outcomes if item.status == AgentRunStatus.SKIPPED.value]),
            "confidence_avg": round(sum(confidence_values) / len(confidence_values), 3)
            if confidence_values
            else 0.0,
            "top_actions": actions[:8],
            "limitations": sorted(set(limitations))[:12],
            "data_gaps": sorted(set(gaps))[:12],
            "video": {
                "id": ctx.video.get("id"),
                "title": ctx.video.get("title"),
                "views": ctx.video.get("views"),
                "duration_seconds": ctx.video.get("duration_seconds"),
            },
        }

        markdown = self._render_markdown(analysis, plan, outcomes, outputs, summary)
        storage = storage_service.get_storage(self.settings)
        key = storage_service.tenant_key(analysis.tenant_id, "reports", f"{analysis.id}.md")
        path = await storage.save(key, markdown.encode("utf-8"), content_type="text/markdown")
        report = Report(
            tenant_id=analysis.tenant_id,
            analysis_id=analysis.id,
            title=f"Báo cáo phân tích: {ctx.video.get('title', 'video')[:150]}",
            format=ReportFormat.MARKDOWN.value,
            status="ready",
            storage_path=path,
            watermark="mock" if analysis.data_mode == DataMode.MOCK.value else "none",
            created_by=analysis.created_by,
        )
        db.add(report)
        await db.flush()
        return report.id, summary

    def _render_markdown(
        self,
        analysis: Analysis,
        plan: list[dict[str, Any]],
        outcomes: list[StepResult],
        outputs: dict[str, AgentOutput],
        summary: dict[str, Any],
    ) -> str:
        lines: list[str] = []
        if analysis.data_mode == DataMode.MOCK.value:
            lines.append("> ⚠️ **DỮ LIỆU MOCK** — báo cáo mô phỏng, không phải số liệu YouTube thật.\n")
        lines.append("# Báo cáo phân tích video\n")
        lines.append(f"- Chế độ dữ liệu: **{analysis.data_mode}**")
        lines.append(f"- Chế độ phân tích: **{analysis.mode}**")
        lines.append(f"- Video: {summary['video'].get('title')} (`{summary['video'].get('id')}`)")
        lines.append(f"- Agent hoàn thành: {summary['agents_succeeded']}/{summary['agents_total']}")
        lines.append(f"- Độ tin trung bình: {summary['confidence_avg']}\n")
        lines.append("## Việc nên làm trước\n")
        for index, action in enumerate(summary["top_actions"], start=1):
            lines.append(
                f"{index}. **{action['action']}** — tác động: {action['impact']}, "
                f"công sức: {action['effort']} ({action['agent']})"
            )
        lines.append("\n## Chi tiết từng agent\n")
        for outcome in outcomes:
            output = outputs.get(outcome.agent_key)
            status = outcome.status
            lines.append(f"### {AGENTS_BY_KEY[outcome.agent_key].name_vi} — {status}")
            if output is None:
                lines.append(f"_Không có kết quả: {outcome.error_code or 'không chạy'}_\n")
                continue
            lines.append(output.summary)
            for finding in output.findings:
                lines.append(
                    f"- {finding.claim} _(tin cậy {finding.confidence:.2f}; "
                    f"nguồn: {', '.join(finding.evidence_refs)})_"
                )
            lines.append("")
        lines.append("## Giới hạn và dữ liệu còn thiếu\n")
        for item in summary["limitations"]:
            lines.append(f"- {item}")
        for item in summary["data_gaps"]:
            lines.append(f"- Thiếu: {item}")
        lines.append("\n## Kế hoạch các bước đã chạy\n")
        for step in plan:
            lines.append(
                f"{step['step_no']}. {step['name_vi']} "
                f"(phụ thuộc: {', '.join(step['depends_on']) or 'không'})"
            )
        return "\n".join(lines) + "\n"

    async def _fail(self, db: AsyncSession, analysis: Analysis, code: str, message: str) -> DirectorOutcome:
        analysis.status = AnalysisStatus.FAILED.value
        analysis.error_code = code[:64]
        analysis.error_message = message[:2000]
        analysis.finished_at = datetime.now(UTC)
        await db.flush()
        logger.warning("director.failed", extra={"analysis_id": str(analysis.id), "code": code})
        return DirectorOutcome(status=analysis.status, partial=False, error_code=code, error_message=message)


__all__ = ["DirectorOutcome", "MasterDirector", "SUPPORTED_MODES", "MODE_NOT_AVAILABLE", "AgentKey"]
