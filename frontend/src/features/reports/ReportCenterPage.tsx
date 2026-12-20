import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { vi } from "../../i18n/vi";
import { api } from "../../lib/api";
import type { Analysis } from "../../lib/types";
import { errorMessage, formatDateTime } from "../../lib/format";
import { DataModeBadge, EmptyState, ErrorBanner, PageHeader, Spinner, StatusPill } from "../../components/ui";

export function ReportCenterPage() {
  const [items, setItems] = useState<Analysis[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const data = await api.listAnalyses({ limit: 50, status: "completed" });
        if (active) setItems(data);
      } catch (caught) {
        if (active) setError(errorMessage(caught));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  return (
    <div>
      <PageHeader title={vi.reports.title} subtitle={vi.reports.subtitle} />

      {error ? <ErrorBanner message={error} /> : null}
      {loading ? (
        <Spinner />
      ) : items.length === 0 ? (
        <EmptyState
          title={vi.reports.noReports}
          action={
            <Link to="/studio" className="btn-primary">
              {vi.dashboard.newAnalysis}
            </Link>
          }
        />
      ) : (
        <ul className="divide-y divide-slate-200 overflow-hidden rounded-2xl border border-slate-200 bg-white">
          {items.map((analysis) => (
            <li key={analysis.id} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-slate-900">
                  {analysis.summary?.video.title ?? "Báo cáo phân tích"}
                </p>
                <p className="mt-0.5 text-xs text-slate-500">{formatDateTime(analysis.finished_at ?? analysis.created_at)}</p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <DataModeBadge mode={analysis.data_mode} />
                <StatusPill status={analysis.status} />
                <Link className="btn-ghost !px-3 !py-1" to={`/reports/${analysis.id}`}>
                  {vi.reports.open}
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
