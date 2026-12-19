import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { vi } from "../../i18n/vi";
import { api } from "../../lib/api";
import type { ReportContent } from "../../lib/types";
import { errorMessage } from "../../lib/format";
import { renderMarkdown } from "../../lib/markdown";
import { DataModeBadge, ErrorBanner, PageHeader, Spinner } from "../../components/ui";

export function ReportPage() {
  const { analysisId = "" } = useParams();
  const [content, setContent] = useState<ReportContent | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const data = await api.getReport(analysisId);
        if (active) setContent(data);
      } catch (caught) {
        if (active) setError(errorMessage(caught));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [analysisId]);

  const html = useMemo(() => (content ? renderMarkdown(content.markdown) : ""), [content]);

  const download = () => {
    if (!content) return;
    const blob = new Blob([content.markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `report-${content.report.analysis_id}.md`;
    link.click();
    URL.revokeObjectURL(url);
  };

  if (loading) return <Spinner />;
  if (!content) return <ErrorBanner message={error ?? vi.common.error} />;

  return (
    <div>
      <PageHeader
        title={content.report.title}
        subtitle={vi.reports.title}
        actions={
          <>
            <DataModeBadge mode={content.data_mode} />
            <button type="button" className="btn-ghost" onClick={download}>
              {vi.common.download}
            </button>
            <Link className="btn-ghost" to={`/analyses/${content.report.analysis_id}`}>
              {vi.common.back}
            </Link>
          </>
        }
      />

      {content.data_mode === "mock" || content.report.watermark === "mock" ? (
        <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm font-medium text-amber-900">
          {vi.reports.watermarkMock}
        </div>
      ) : null}

      <article
        className="card prose-sm max-w-none space-y-2 text-sm leading-relaxed text-slate-800 [&_blockquote]:rounded-r-lg [&_blockquote]:border-l-4 [&_blockquote]:border-amber-400 [&_blockquote]:bg-amber-50 [&_blockquote]:px-3 [&_blockquote]:py-2 [&_h1]:mt-2 [&_h1]:text-xl [&_h1]:font-semibold [&_h2]:mt-4 [&_h2]:text-lg [&_h2]:font-semibold [&_h3]:mt-3 [&_h3]:font-semibold [&_li]:ml-5 [&_li]:list-disc [&_p]:mt-1"
        dangerouslySetInnerHTML={{ __html: html }}
      />
    </div>
  );
}
