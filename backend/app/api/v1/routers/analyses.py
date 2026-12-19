"""ANA-01..07 + RPT-01..03: phân tích video, agent và báo cáo."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.agents.spec import ordered_agents
from app.core.config import get_settings
from app.core.errors import StorageUnavailableError
from app.db.deps import CurrentPrincipal, TenantDb, require_role
from app.schemas.analysis import (
    AgentCatalogItem,
    AgentRunOut,
    AnalysisCreate,
    AnalysisCreated,
    AnalysisDetail,
    AnalysisOut,
    ArtifactOut,
    ReportContent,
    ReportOut,
)
from app.services import analyses as analyses_service
from app.services import storage as storage_service

router = APIRouter(tags=["analyses"])
_analyst = Annotated[object, Depends(require_role("analyst"))]


@router.post(
    "/analyses",
    response_model=AnalysisCreated,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Tạo phân tích video (xếp hàng cho worker)",
)
async def create_analysis(
    payload: AnalysisCreate,
    principal: CurrentPrincipal,
    db: TenantDb,
    _role: _analyst,
) -> AnalysisCreated:
    settings = get_settings()
    analysis, job = await analyses_service.create_analysis(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        payload=payload,
        settings=settings,
    )
    await db.commit()
    return AnalysisCreated(
        id=analysis.id,
        status=analysis.status,
        data_mode=analysis.data_mode,
        mode=analysis.mode,
        job_id=job.id,
    )


@router.get("/analyses", response_model=list[AnalysisOut], summary="Lịch sử phân tích")
async def list_analyses(
    principal: CurrentPrincipal,
    db: TenantDb,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> list[AnalysisOut]:
    rows, _total = await analyses_service.list_analyses(
        db, tenant_id=principal.tenant_id, limit=limit, offset=offset, status=status_filter
    )
    return [AnalysisOut.model_validate(row) for row in rows]


@router.get("/analyses/{analysis_id}", response_model=AnalysisDetail, summary="Chi tiết một phân tích")
async def get_analysis(analysis_id: uuid.UUID, principal: CurrentPrincipal, db: TenantDb) -> AnalysisDetail:
    detail = await analyses_service.get_detail(db, tenant_id=principal.tenant_id, analysis_id=analysis_id)
    return AnalysisDetail(
        analysis=AnalysisOut.model_validate(detail["analysis"]),
        runs=[AgentRunOut.model_validate(run) for run in detail["runs"]],
        artifacts=[ArtifactOut.model_validate(item) for item in detail["artifacts"]],
        evidence_count=detail["evidence_count"],
    )


@router.get("/analyses/{analysis_id}/runs", response_model=list[AgentRunOut], summary="Trạng thái từng agent")
async def list_runs(analysis_id: uuid.UUID, principal: CurrentPrincipal, db: TenantDb) -> list[AgentRunOut]:
    detail = await analyses_service.get_detail(db, tenant_id=principal.tenant_id, analysis_id=analysis_id)
    return [AgentRunOut.model_validate(run) for run in detail["runs"]]


@router.post(
    "/analyses/{analysis_id}/cancel",
    response_model=AnalysisOut,
    summary="Huỷ phân tích đang chờ",
)
async def cancel_analysis(
    analysis_id: uuid.UUID, principal: CurrentPrincipal, db: TenantDb, _role: _analyst
) -> AnalysisOut:
    analysis = await analyses_service.cancel_analysis(
        db, tenant_id=principal.tenant_id, analysis_id=analysis_id
    )
    await db.commit()
    return AnalysisOut.model_validate(analysis)


@router.get("/analyses/{analysis_id}/report", response_model=ReportContent, summary="Nội dung báo cáo")
async def get_report(analysis_id: uuid.UUID, principal: CurrentPrincipal, db: TenantDb) -> ReportContent:
    settings = get_settings()
    report = await analyses_service.get_report(db, tenant_id=principal.tenant_id, analysis_id=analysis_id)
    analysis = await analyses_service.get_analysis(db, tenant_id=principal.tenant_id, analysis_id=analysis_id)
    markdown = ""
    if report.storage_path:
        storage = storage_service.get_storage(settings)
        try:
            markdown = (await storage.read(report.storage_path)).decode("utf-8")
        except storage_service.StorageError as exc:
            # Báo cáo rỗng trông như "đã xong" nhưng không có nội dung: phải báo lỗi rõ ràng.
            raise StorageUnavailableError(details={"analysis_id": str(analysis_id)}) from exc
    return ReportContent(
        report=ReportOut.model_validate(report),
        markdown=markdown,
        data_mode=analysis.data_mode,
    )


@router.get("/agents", response_model=list[AgentCatalogItem], summary="Danh mục 10 agent")
async def list_agents(_principal: CurrentPrincipal) -> list[AgentCatalogItem]:
    return [
        AgentCatalogItem(
            key=spec.key,
            name_vi=spec.name_vi,
            role_vi=spec.role_vi,
            order=spec.order,
            mission=spec.mission,
            requires=list(spec.requires),
            depends_on=list(spec.depends_on),
            limitations=list(spec.limitations),
            tags=list(spec.tags),
        )
        for spec in ordered_agents()
    ]
