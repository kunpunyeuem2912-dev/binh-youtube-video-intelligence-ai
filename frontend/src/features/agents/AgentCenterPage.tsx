import { useEffect, useState } from "react";
import { vi } from "../../i18n/vi";
import { api } from "../../lib/api";
import type { AgentCatalogItem } from "../../lib/types";
import { errorMessage } from "../../lib/format";
import { Badge, ErrorBanner, PageHeader, Spinner } from "../../components/ui";

export function AgentCenterPage() {
  const [agents, setAgents] = useState<AgentCatalogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const data = await api.listAgents();
        if (active) setAgents(data);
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
      <PageHeader title={vi.agents.title} subtitle={vi.agents.subtitle} />

      <section className="card mb-6 border-brand-100 bg-brand-50/60">
        <h2 className="text-base font-semibold text-brand-900">{vi.agents.directorTitle}</h2>
        <p className="mt-2 text-sm text-brand-900/80">{vi.agents.directorBody}</p>
      </section>

      {error ? <ErrorBanner message={error} /> : null}
      {loading ? (
        <Spinner />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {agents.map((agent) => (
            <article key={agent.key} className="card flex flex-col">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">{agent.name_vi}</h3>
                  <p className="text-xs text-slate-500">{agent.role_vi}</p>
                </div>
                <Badge tone="info">#{agent.order}</Badge>
              </div>
              <p className="mt-3 text-sm text-slate-600">{agent.mission}</p>

              <dl className="mt-3 space-y-1 text-xs text-slate-500">
                <div className="flex gap-1">
                  <dt className="font-medium text-slate-600">{vi.agents.requires}:</dt>
                  <dd>{agent.requires.join(", ") || "—"}</dd>
                </div>
                <div className="flex gap-1">
                  <dt className="font-medium text-slate-600">{vi.agents.dependsOn}:</dt>
                  <dd>{agent.depends_on.join(", ") || "—"}</dd>
                </div>
              </dl>

              {agent.limitations.length > 0 ? (
                <div className="mt-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-800">
                  <p className="font-medium">{vi.agents.limitations}</p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4">
                    {agent.limitations.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
