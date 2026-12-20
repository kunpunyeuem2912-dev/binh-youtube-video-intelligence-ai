import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import type { ReactNode } from "react";
import { vi } from "../i18n/vi";
import { useAuth } from "../features/auth/AuthProvider";
import { LoginPage } from "../features/auth/LoginPage";
import { RegisterPage } from "../features/auth/RegisterPage";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { StudioPage } from "../features/analysis/StudioPage";
import { AnalysisDetailPage } from "../features/analysis/AnalysisDetailPage";
import { HistoryPage } from "../features/analysis/HistoryPage";
import { AgentCenterPage } from "../features/agents/AgentCenterPage";
import { ReportCenterPage } from "../features/reports/ReportCenterPage";
import { ReportPage } from "../features/reports/ReportPage";
import { AppLayout } from "./layout";

function FullPageSpinner() {
  return (
    <div className="grid min-h-screen place-items-center text-sm text-slate-500">{vi.common.loading}</div>
  );
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "loading") return <FullPageSpinner />;
  if (status === "anon") return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

export function AppRouter() {
  const { status } = useAuth();

  return (
    <Routes>
      <Route
        path="/login"
        element={status === "loading" ? <FullPageSpinner /> : <LoginPage />}
      />
      <Route
        path="/register"
        element={status === "loading" ? <FullPageSpinner /> : <RegisterPage />}
      />
      <Route
        element={
          <RequireAuth>
            <AppLayout />
          </RequireAuth>
        }
      >
        <Route path="/" element={<DashboardPage />} />
        <Route path="/studio" element={<StudioPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/analyses/:analysisId" element={<AnalysisDetailPage />} />
        <Route path="/agents" element={<AgentCenterPage />} />
        <Route path="/reports" element={<ReportCenterPage />} />
        <Route path="/reports/:analysisId" element={<ReportPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
