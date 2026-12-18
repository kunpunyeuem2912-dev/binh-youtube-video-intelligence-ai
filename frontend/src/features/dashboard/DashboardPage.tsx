import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { vi } from "../../i18n/vi";
import { api } from "../../lib/api";
import type { Analysis, LimitsResponse } from "../../lib/types";
import { errorMessage, formatDateTime, formatNumber, formatPercent } from "../../lib/format";
import { DataModeBadge, EmptyState, ErrorBanner, MockNotice, PageHeader, Spinner, Stat, StatusPill } from "../../components/ui";

export function DashboardPage() {
  const [limits, setLimits] = useState<LimitsResponse | null>(null);
  const [analyses, setAnalyses] = useState<Analysis[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [limitsData, analysesData] = await Promise.all([api.limits(), api.listAnalyses({ limit: 5 })]);
      setLimits(limitsData);
      setAnalyses(analysesData);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const mockEnabled = limits?.features.mock_mode ?? false;

  return (
    <div>
      <PageHeader
        title={vi.dashboard.title}
        subtitle={vi.dashboard.subtitle}
        actions={
          <Link to="/studio" className="btn-primary">
            {vi.dashboard.newAnalysis}
          </Link>
        }
      />

      {error ? <ErrorBanner message={error} onRetry={() => void load()} /> : null}
      {mockEnabled ? (
        <div className="mb-4">
          <MockNotice />
        </div>
      ) : null}

      {loading ? (
        <Spinner />
      ) : (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label={vi.dashboard.usageToday} value={formatNumber(limits?.usage.analyses_today ?? 0)} hint={`giới hạn ${formatNumber(limits?.limits.analyses_per_day ?? 0)}/ngày`} />
            <Stat label={vi.dashboard.tokensMonth} value={formatNumber(limits?.usage.llm_tokens_month ?? 0)} hint={`ngân sách ${formatNumber(limits?.limits.llm_tokens_per_month ?? 0)}`} />
            <Stat label={vi.dashboard.youtubeUnits} value={formatNumber(limits?.usage.youtube_units_today ?? 0)} hint={`quota ${formatNumber(limits?.limits.youtube_units_per_day ?? 0)}/ngày`} />
            <Stat label={vi.dashboard.plan} value={(limits?.plan ?? "free").toUpperCase()} hint="ngân sách 0 đồng" />
          </div>

          <section>
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">{vi.dashboard.recent}</h2>
              <Link className="text-sm font-medium text-brand-700 hover:underline" to="/history">
                {vi.nav.history}
              </Link>
            </div>
            {analyses.length === 0 ? (
              <EmptyState
                title={vi.common.empty}
                hint="Chạy phân tích đầu tiên trong Video Analysis Studio."
                action={
                  <Link to="/studio" className="btn-primary">
                    {vi.dashboard.newAnalysis}
                  </Link>
                }
              />
            ) : (
              <ul className="divide-y divide-slate-200 overflow-hidden rounded-2xl border border-slate-200 bg-white">
                {analyses.map((analysis) => (
                  <li key={analysis.id}>
                    <Link
                      to={`/analyses/${analysis.id}`}
                      className="flex flex-col gap-2 px-4 py-3 transition hover:bg-slate-50 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium text-slate-900">
                          {analysis.summary?.video.title ?? (analysis.params.video_url as string | undefined) ?? "Phân tích video"}
                        </p>
                        <p className="mt-0.5 text-xs text-slate-500">
                          {formatDateTime(analysis.created_at)} · {analysis.mode}
                          {analysis.summary ? ` · ${formatPercent(analysis.summary.confidence_avg)} tin cậy` : ""}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <DataModeBadge mode={analysis.data_mode} />
                        <StatusPill status={analysis.status} />
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
