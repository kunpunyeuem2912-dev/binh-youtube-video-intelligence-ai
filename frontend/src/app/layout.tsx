import { NavLink, Outlet, useNavigate } from "react-router-dom";
import type { ReactNode } from "react";
import { vi } from "../i18n/vi";
import { useAuth } from "../features/auth/AuthProvider";

const NAV_ITEMS: { to: string; label: string; short: string }[] = [
  { to: "/", label: vi.nav.dashboard, short: "Tổng quan" },
  { to: "/studio", label: vi.nav.studio, short: "Studio" },
  { to: "/history", label: vi.nav.history, short: "Lịch sử" },
  { to: "/agents", label: vi.nav.agents, short: "Agent" },
  { to: "/reports", label: vi.nav.reports, short: "Báo cáo" },
];

function Brand() {
  return (
    <div className="flex items-center gap-2">
      <span className="grid h-9 w-9 place-items-center rounded-xl bg-brand-600 text-sm font-bold text-white">
        BY
      </span>
      <div className="leading-tight">
        <p className="text-sm font-semibold text-slate-900">Bình YouTube</p>
        <p className="text-xs text-slate-500">Video Intelligence AI</p>
      </div>
    </div>
  );
}

function SidebarLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <NavLink
      to={to}
      end={to === "/"}
      className={({ isActive }) =>
        `flex items-center rounded-xl px-3 py-2 text-sm font-medium transition ${
          isActive ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100"
        }`
      }
    >
      {children}
    </NavLink>
  );
}

export function AppLayout() {
  const { user, role, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="min-h-screen bg-slate-50">
      <aside className="fixed inset-y-0 left-0 hidden w-64 flex-col border-r border-slate-200 bg-white px-4 py-5 lg:flex">
        <Brand />
        <nav className="mt-6 flex flex-1 flex-col gap-1">
          {NAV_ITEMS.map((item) => (
            <SidebarLink key={item.to} to={item.to}>
              {item.label}
            </SidebarLink>
          ))}
        </nav>
        <div className="rounded-xl bg-slate-50 p-3 text-xs text-slate-600">
          <p className="truncate font-medium text-slate-800">{user?.email}</p>
          <p className="mt-0.5 uppercase tracking-wide text-slate-500">vai trò: {role ?? "—"}</p>
          <button type="button" className="mt-2 text-brand-700 hover:underline" onClick={handleLogout}>
            {vi.auth.logout}
          </button>
        </div>
      </aside>

      <header className="sticky top-0 z-20 flex items-center justify-between border-b border-slate-200 bg-white/90 px-4 py-3 backdrop-blur lg:hidden">
        <Brand />
        <button type="button" className="text-sm font-medium text-slate-600" onClick={handleLogout}>
          {vi.auth.logout}
        </button>
      </header>

      <main className="mx-auto w-full max-w-6xl px-4 pb-24 pt-6 lg:pl-72 lg:pr-8 lg:pb-10">
        <Outlet />
      </main>

      <nav className="fixed inset-x-0 bottom-0 z-20 grid grid-cols-5 border-t border-slate-200 bg-white pb-[env(safe-area-inset-bottom)] lg:hidden">
        {NAV_ITEMS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            className={({ isActive }) =>
              `flex flex-col items-center gap-0.5 py-2 text-[11px] font-medium ${
                isActive ? "text-brand-700" : "text-slate-500"
              }`
            }
          >
            {item.short}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
