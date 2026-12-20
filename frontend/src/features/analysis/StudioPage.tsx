import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { vi } from "../../i18n/vi";
import { api } from "../../lib/api";
import type { AgentCatalogItem, AnalysisMode, DataMode, LimitsResponse } from "../../lib/types";
import { errorMessage } from "../../lib/format";
import { ErrorBanner, Field, PageHeader, Spinner } from "../../components/ui";

export function StudioPage() {
  const navigate = useNavigate();
  const [limits, setLimits] = useState<LimitsResponse | null>(null);
  const [agents, setAgents] = useState<AgentCatalogItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [videoUrl, setVideoUrl] = useState("");
  const [mode, setMode] = useState<AnalysisMode>("video_public");
  const [dataMode, setDataMode] = useState<DataMode>("mock");
  const [focus, setFocus] = useState("");
  const [selectedAgents, setSelectedAgents] = useState<string[]>([]);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const [limitsData, agentsData] = await Promise.all([api.limits(), api.listAgents()]);
        if (!active) return;
        setLimits(limitsData);
        setAgents(agentsData);
        setDataMode(limitsData.features.mock_mode ? "mock" : "live");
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

  const liveAvailable = useMemo(() => limits?.data_modes_available.includes("live") ?? false, [limits]);
  const mockAvailable = limits?.features.mock_mode ?? false;

  const toggleAgent = (key: string) => {
    setSelectedAgents((current) =>
      current.includes(key) ? current.filter((item) => item !== key) : [...current, key],
    );
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const created = await api.createAnalysis({
        mode,
        video_url: videoUrl.trim(),
        data_mode: dataMode,
        ...(selectedAgents.length > 0 ? { agents: selectedAgents } : {}),
        ...(focus.trim() ? { focus: focus.trim() } : {}),
      });
      navigate(`/analyses/${created.id}`);
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <Spinner />;

  return (
    <div>
      <PageHeader title={vi.studio.title} subtitle={vi.studio.subtitle} />

      <form className="grid gap-6 lg:grid-cols-3" onSubmit={handleSubmit}>
        <div className="card space-y-4 lg:col-span-2">
          {error ? <ErrorBanner message={error} /> : null}

          <Field label={vi.studio.videoUrl} hint={vi.studio.videoUrlHint} htmlFor="video-url">
            <input
              id="video-url"
              className="input"
              type="url"
              required
              placeholder="https://www.youtube.com/watch?v=…"
              value={videoUrl}
              onChange={(event) => setVideoUrl(event.target.value)}
            />
          </Field>

          <Field label={vi.studio.mode}>
            <div className="grid gap-2 sm:grid-cols-3">
              <label className="flex cursor-pointer items-start gap-2 rounded-xl border border-slate-200 p-3 text-sm has-[:checked]:border-brand-500 has-[:checked]:bg-brand-50">
                <input
                  type="radio"
                  name="mode"
                  className="mt-0.5"
                  checked={mode === "video_public"}
                  onChange={() => setMode("video_public")}
                />
                <span>
                  <span className="font-medium text-slate-800">{vi.studio.modeVideoPublic}</span>
                  <span className="block text-xs text-slate-500">Dữ liệu công khai qua YouTube Data API</span>
                </span>
              </label>
              <div className="rounded-xl border border-dashed border-slate-300 p-3 text-sm text-slate-400">
                <span className="font-medium">{vi.studio.modeChannelOwned}</span>
                <span className="block text-xs">{vi.studio.unavailable}</span>
              </div>
              <div className="rounded-xl border border-dashed border-slate-300 p-3 text-sm text-slate-400">
                <span className="font-medium">{vi.studio.modeCompetitor}</span>
                <span className="block text-xs">{vi.studio.unavailable}</span>
              </div>
            </div>
          </Field>

          <Field label={vi.studio.dataMode}>
            <div className="flex flex-col gap-2 sm:flex-row">
              <label className={`flex flex-1 items-start gap-2 rounded-xl border p-3 text-sm ${dataMode === "mock" ? "border-amber-400 bg-amber-50" : "border-slate-200"}`}>
                <input
                  type="radio"
                  name="data-mode"
                  className="mt-0.5"
                  disabled={!mockAvailable}
                  checked={dataMode === "mock"}
                  onChange={() => setDataMode("mock")}
                />
                <span>
                  <span className="font-medium text-slate-800">{vi.studio.mock}</span>
                  <span className="block text-xs text-slate-500">Không gọi API ngoài, kết quả có watermark.</span>
                </span>
              </label>
              <label className={`flex flex-1 items-start gap-2 rounded-xl border p-3 text-sm ${dataMode === "live" ? "border-emerald-400 bg-emerald-50" : "border-slate-200"}`}>
                <input
                  type="radio"
                  name="data-mode"
                  className="mt-0.5"
                  disabled={!liveAvailable}
                  checked={dataMode === "live"}
                  onChange={() => setDataMode("live")}
                />
                <span>
                  <span className="font-medium text-slate-800">{vi.studio.live}</span>
                  <span className="block text-xs text-slate-500">
                    {liveAvailable ? "Cần YOUTUBE_API_KEY và GEMINI_API_KEY trên máy chủ." : "Máy chủ chưa cấu hình khoá API."}
                  </span>
                </span>
              </label>
            </div>
          </Field>

          <Field label={vi.studio.focus} htmlFor="focus">
            <input
              id="focus"
              className="input"
              type="text"
              maxLength={500}
              placeholder={vi.studio.focusPlaceholder}
              value={focus}
              onChange={(event) => setFocus(event.target.value)}
            />
          </Field>

          <button type="submit" className="btn-primary w-full sm:w-auto" disabled={submitting}>
            {submitting ? vi.studio.submitting : vi.studio.submit}
          </button>
        </div>

        <div className="card">
          <h2 className="text-sm font-semibold text-slate-900">{vi.studio.agents}</h2>
          <p className="mt-1 text-xs text-slate-500">{vi.studio.agentsHint}</p>
          <ul className="mt-3 space-y-2">
            {agents.map((agent) => (
              <li key={agent.key}>
                <label className="flex items-start gap-2 rounded-lg px-1 py-1 text-sm hover:bg-slate-50">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={selectedAgents.includes(agent.key)}
                    onChange={() => toggleAgent(agent.key)}
                  />
                  <span>
                    <span className="font-medium text-slate-800">{agent.name_vi}</span>
                    <span className="block text-xs text-slate-500">{agent.role_vi}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </div>
      </form>
    </div>
  );
}
