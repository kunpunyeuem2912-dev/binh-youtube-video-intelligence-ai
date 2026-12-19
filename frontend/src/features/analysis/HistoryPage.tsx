import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { vi } from "../../i18n/vi";
import { api } from "../../lib/api";
import type { Analysis } from "../../lib/types";
import { errorMessage, formatDateTime, formatPercent } from "../../lib/format";
import { DataModeBadge, EmptyState, ErrorBanner, PageHeader, Spinner, StatusPill } from "../../components/ui";

const PAGE_SIZE = 20;
const STATUS_OPTIONS = ["", "queued", "running", "completed", "failed", "cancelled"] as const;

export function HistoryPage() {
  const [items, setItems] = useState<Analysis[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (status: string) => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.listAnalyses({ limit: PAGE_SIZE, offset: 0, ...(status ? { status } : {}) });
      setItems(data);
      setHasMore(data.length === PAGE_SIZE);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(statusFilter);
  }, [load, statusFilter]);

  const loadMore = async () => {
    setLoadingMore(true);
    try {
      const data = await api.listAnalyses({
        limit: PAGE_SIZE,
        offset: items.length,
        ...(statusFilter ? { status: statusFilter } : {}),
      });
      setItems((current) => [...current, ...data]);
      setHasMore(data.length === PAGE_SIZE);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <div>
      <PageHeader title={vi.history.title} subtitle={vi.history.subtitle} />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <label className="text-sm text-slate-600" htmlFor="status-filter">
          {vi.history.status}
        </label>
        <select
          id="status-filter"
          className="input max-w-[220px]"
          value={statusFilter}
          onChange={(event) => setStatusFilter(event.target.value)}
        >
          {STATUS_OPTIONS.map((option) => (
            <option key={option || "all"} value={option}>
              {option ? vi.status[option as keyof typeof vi.status] : vi.common.all}
            </option>
          ))}
        </select>
        <button type="button" className="btn-ghost" onClick={() => void load(statusFilter)}>
          {vi.common.refresh}
        </button>
      </div>

      {error ? <ErrorBanner message={error} onRetry={() => void load(statusFilter)} /> : null}

      {loading ? (
        <Spinner />
      ) : items.length === 0 ? (
        <EmptyState
          title={vi.common.empty}
          hint="Chạy phân tích đầu tiên để xem lịch sử ở đây."
          action={
            <Link to="/studio" className="btn-primary">
              {vi.dashboard.newAnalysis}
            </Link>
          }
        />
      ) : (
        <>
          <ul className="divide-y divide-slate-200 overflow-hidden rounded-2xl border border-slate-200 bg-white">
            {items.map((analysis) => (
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
          {hasMore ? (
            <div className="mt-4 flex justify-center">
              <button type="button" className="btn-ghost" onClick={() => void loadMore()} disabled={loadingMore}>
                {loadingMore ? vi.common.loading : vi.history.loadMore}
              </button>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
