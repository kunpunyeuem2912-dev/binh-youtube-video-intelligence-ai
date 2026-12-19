import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { api } from "../../lib/api";
import type { User } from "../../lib/types";

interface AuthState {
  status: "loading" | "anon" | "authed";
  user: User | null;
  tenantId: string | null;
  role: string | null;
}

interface AuthContextValue extends AuthState {
  login: (email: string, password: string) => Promise<void>;
  register: (email: string, password: string, workspaceName: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({
    status: "loading",
    user: null,
    tenantId: null,
    role: null,
  });

  useEffect(() => {
    let active = true;
    void (async () => {
      const tokens = await api.refresh();
      if (!active) return;
      setState(
        tokens
          ? { status: "authed", user: tokens.user, tenantId: tokens.tenant_id, role: tokens.role }
          : { status: "anon", user: null, tenantId: null, role: null },
      );
    })();
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const tokens = await api.login(email, password);
    setState({ status: "authed", user: tokens.user, tenantId: tokens.tenant_id, role: tokens.role });
  }, []);

  const register = useCallback(async (email: string, password: string, workspaceName: string) => {
    const tokens = await api.register(email, password, workspaceName);
    setState({ status: "authed", user: tokens.user, tenantId: tokens.tenant_id, role: tokens.role });
  }, []);

  const logout = useCallback(async () => {
    await api.logout();
    setState({ status: "anon", user: null, tenantId: null, role: null });
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({ ...state, login, register, logout }),
    [state, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth phải dùng bên trong AuthProvider");
  return context;
}
