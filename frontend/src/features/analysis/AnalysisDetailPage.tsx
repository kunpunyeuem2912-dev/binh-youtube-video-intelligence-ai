import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { vi } from "../../i18n/vi";
import { api } from "../../lib/api";
import type { AnalysisDetail, AgentRun, Artifact, PlanStep } from "../../lib/types";
import {
  errorMessage,
  formatDateTime,
  formatDuration,
  formatNumber,
  formatPercent,
  isTerminal,
} from "../../lib/format";
import {
  Badge,
  DataModeBadge,
  ErrorBanner,
  PageHeader,
  Spinner,
  Stat,
  StatusPill,
} from "../../components/ui";

const IMPACT_TONE = { cao: "success", trung_binh: "info", thap: "neutral" } as const;

function AgentResultCard({ artifact }: { artifact: Artifact }) {
  const payload = artifact.payload;
  return (
    <details className="group rounded-2xl border border-slate-200 bg-white">
      <summary className="flex cursor-pointer items-center justify-between gap-3 px-4 py-3">
        <span className="flex min-w-0 flex-col">
          <span className="text-sm font-semibold text-slate-900">{payload.agent_key}</span>
          <span className="truncate text-xs text-slate-500">{payload.summary}</span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <Badge tone="info">{vi.analysis.confidence}: {formatPercent(artifact.confidence_avg)}</Badge>
          <span className="text-xs text-slate-400 group-open:rotate-180">▾</span>
        </span>
      </summary>
      <div className="space-y-4 border-t border-slate-100 px-4 py-4">
        <section>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{vi.analysis.findings}</h3>
          <ul className="mt-2 space-y-3">
            {payload.findings.map((finding, index) => (
              <li key={index} className="rounded-xl bg-slate-50 p-3">
                <p className="text-sm text-slate-800">{finding.claim}</p>
                <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <span>{vi.analysis.confidence}: {formatPercent(finding.confidence)}</span>
                  <span>·</span>
                  <span>{vi.analysis.evidence}: {finding.evidence_refs.join(", ")}</span>
                </p>
              </li>
            ))}
          </ul>
        </section>

        <section>
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{vi.analysis.recommendations}</h3>
          <ul className="mt-2 space-y-2">
            {payload.recommendations.map((item, index) => (
              <li key={index} className="rounded-xl border border-slate-200 p-3">
                <p className="text-sm font-medium text-slate-800">{item.action}</p>
                <p className="mt-1 text-xs text-slate-500">{item.rationale}</p>
                <div className="mt-2 flex gap-2">
                  <Badge tone={IMPACT_TONE[item.impact]}>{vi.analysis.impact}: {item.impact}</Badge>
                  <Badge tone="neutral">{vi.analysis.effort}: {item.effort}</Badge>
                </div>
              </li>
            ))}
          </ul>
        </section>

        {payload.limitations.length > 0 ? (
          <section>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{vi.analysis.limitations}</h3>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-slate-600">
              {payload.limitations.map((item, index) => (
                <li key={index}>{item}</li>
              ))}
            </ul>
          </section>
        ) : null}

        {payload.data_gaps.length > 0 ? (
          <section>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{vi.analysis.dataGaps}</h3>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-amber-700">
              {payload.data_gaps.map((item, index) => (
                <li key={index}>{item}</li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
    </details>
  );
}

function RunRow({ run }: { run: AgentRun }) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-sm">
      <span className="font-medium text-slate-800">{run.agent_key}</span>
      <span className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <StatusPill status={run.status} />
        <span>{vi.analysis.attempt}: {run.attempt}</span>
        {run.resumed ? (
          <span className="rounded bg-sky-100 px-1.5 py-0.5 text-sky-700">{vi.analysis.resumed}</span>
        ) : null}
        {run.duration_ms ? <span>· {run.duration_ms} ms</span> : null}
        {run.error_code ? <span className="text-rose-600">· {run.error_code}</span> : null}
        {run.skip_reason ? <span>· {vi.analysis.skippedReason}: {run.skip_reason}</span> : null}
      </span>
    </li>
  );
}

export function AnalysisDetailPage() {
  const { analysisId = "" } = useParams();
  const navigate = useNavigate();
  const [detail, setDetail] = useState<AnalysisDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await api.getAnalysis(analysisId);
      setDetail(data);
      setError(null);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  }, [analysisId]);

  useEffect(() => {
    void load();
  }, [load]);

  const status = detail?.analysis.status;
  useEffect(() => {
    if (!status || isTerminal(status)) return;
    const timer = window.setInterval(() => {
      void load();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [status, load]);

  const handleCancel = async () => {
    setCancelling(true);
    try {
      await api.cancelAnalysis(analysisId);
      await load();
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setCancelling(false);
    }
  };

  if (loading) return <Spinner />;
  if (!detail) return <ErrorBanner message={error ?? vi.common.error} onRetry={() => void load()} />;

  const { analysis, runs, artifacts, evidence_count } = detail;
  const summary = analysis.summary;
  const steps: PlanStep[] = analysis.plan?.steps ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        title={summary?.video.title ?? "Phân tích video"}
        subtitle={`${vi.analysis.video}: ${summary?.video.id ?? "—"} · ${formatDateTime(analysis.created_at)}`}
        actions={
          <>
            <DataModeBadge mode={analysis.data_mode} />
            <StatusPill status={analysis.status} />
            {analysis.status === "completed" ? (
              <Link className="btn-primary" to={`/reports/${analysis.id}`}>
                {vi.analysis.viewReport}
              </Link>
            ) : null}
            {analysis.status === "queued" || analysis.status === "planning" ? (
              <button type="button" className="btn-ghost" onClick={handleCancel} disabled={cancelling}>
                {vi.analysis.cancel}
              </button>
            ) : null}
            <button type="button" className="btn-ghost" onClick={() => navigate("/history")}>
              {vi.common.back}
            </button>
          </>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}

      {analysis.partial ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          {vi.analysis.partial}
        </div>
      ) : null}

      {analysis.status === "failed" ? (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <p className="font-semibold">{analysis.error_code ?? vi.analysis.error}</p>
          <p className="mt-1">{analysis.error_message ?? vi.common.unknown}</p>
        </div>
      ) : null}

      {!isTerminal(analysis.status) ? (
        <p className="text-sm text-slate-500">{vi.analysis.polling}</p>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Agent"
          value={`${summary?.agents_succeeded ?? 0}/${summary?.agents_total ?? steps.length}`}
          hint={`lỗi ${summary?.agents_failed ?? 0} · bỏ qua ${summary?.agents_skipped ?? 0}`}
        />
        <Stat label={vi.analysis.confidence} value={formatPercent(summary?.confidence_avg ?? 0)} />
        <Stat label={vi.analysis.evidence} value={formatNumber(evidence_count)} hint="nguồn dữ liệu đã lưu" />
        <Stat label={vi.analysis.views} value={formatNumber(summary?.video.views ?? null)} hint={`${vi.analysis.duration}: ${formatDuration(summary?.video.duration_seconds ?? null)}`} />
      </div>

      {summary && summary.top_actions.length > 0 ? (
        <section className="card">
          <h2 className="text-base font-semibold text-slate-900">{vi.analysis.actions}</h2>
          <ol className="mt-3 space-y-2">
            {summary.top_actions.map((action, index) => (
              <li key={index} className="rounded-xl bg-slate-50 p-3">
                <p className="text-sm font-medium text-slate-900">
                  {index + 1}. {action.action}
                </p>
                <p className="mt-1 text-xs text-slate-500">{action.rationale}</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <Badge tone={IMPACT_TONE[action.impact]}>{vi.analysis.impact}: {action.impact}</Badge>
                  <Badge tone="neutral">{vi.analysis.effort}: {action.effort}</Badge>
                  <Badge tone="info">{action.agent}</Badge>
                </div>
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      <section className="grid gap-6 lg:grid-cols-2">
        <div className="card">
          <h2 className="text-base font-semibold text-slate-900">{vi.analysis.plan}</h2>
          <ol className="mt-3 space-y-1 text-sm text-slate-700">
            {steps.map((step) => (
              <li key={step.step_no} className="flex items-start justify-between gap-2 rounded-lg px-1 py-1">
                <span>
                  {step.step_no}. <span className="font-medium">{step.name_vi}</span>
                  <span className="block text-xs text-slate-500">{step.role_vi}</span>
                </span>
                <span className="shrink-0 text-xs text-slate-400">
                  {step.depends_on.length > 0 ? `← ${step.depends_on.join(", ")}` : "—"}
                </span>
              </li>
            ))}
            {steps.length === 0 ? <li className="text-sm text-slate-500">{vi.common.empty}</li> : null}
          </ol>
        </div>

        <div className="card">
          <h2 className="text-base font-semibold text-slate-900">{vi.analysis.runs}</h2>
          <ul className="mt-3 divide-y divide-slate-100">
            {runs.map((run) => (
              <RunRow key={run.id} run={run} />
            ))}
            {runs.length === 0 ? <li className="text-sm text-slate-500">{vi.common.empty}</li> : null}
          </ul>
        </div>
      </section>

      {summary && (summary.limitations.length > 0 || summary.data_gaps.length > 0) ? (
        <section className="card">
          <h2 className="text-base font-semibold text-slate-900">{vi.analysis.limitations}</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-600">
            {summary.limitations.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
          {summary.data_gaps.length > 0 ? (
            <>
              <h3 className="mt-4 text-sm font-semibold text-slate-800">{vi.analysis.dataGaps}</h3>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-amber-700">
                {summary.data_gaps.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            </>
          ) : null}
        </section>
      ) : null}

      <section className="space-y-3">
        <h2 className="text-base font-semibold text-slate-900">Kết quả chi tiết từng agent</h2>
        {artifacts.map((artifact) => (
          <AgentResultCard key={artifact.agent_key} artifact={artifact} />
        ))}
        {artifacts.length === 0 ? (
          <p className="text-sm text-slate-500">Chưa có kết quả agent nào.</p>
        ) : null}
      </section>
    </div>
  );
}
