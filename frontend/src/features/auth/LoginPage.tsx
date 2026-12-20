import { useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { vi } from "../../i18n/vi";
import { errorMessage } from "../../lib/format";
import { ErrorBanner, Field } from "../../components/ui";
import { useAuth } from "./AuthProvider";

export function LoginPage() {
  const { status, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (status === "authed") return <Navigate to="/" replace />;

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await login(email.trim(), password);
      const from = (location.state as { from?: string } | null)?.from ?? "/";
      navigate(from, { replace: true });
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto flex min-h-screen w-full max-w-md flex-col justify-center px-4 py-10">
      <div className="mb-6 text-center">
        <p className="text-xs font-semibold uppercase tracking-widest text-brand-600">{vi.appName}</p>
        <h1 className="mt-2 text-2xl font-semibold text-slate-900">{vi.auth.loginTitle}</h1>
        <p className="mt-1 text-sm text-slate-500">{vi.tagline}</p>
      </div>

      <form className="card space-y-4" onSubmit={handleSubmit}>
        {error ? <ErrorBanner message={error} /> : null}
        <Field label={vi.auth.email} htmlFor="email">
          <input
            id="email"
            className="input"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </Field>
        <Field label={vi.auth.password} htmlFor="password">
          <input
            id="password"
            className="input"
            type="password"
            autoComplete="current-password"
            required
            minLength={8}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </Field>
        <button type="submit" className="btn-primary w-full" disabled={submitting}>
          {submitting ? vi.common.loading : vi.auth.login}
        </button>
      </form>

      <p className="mt-4 text-center text-sm text-slate-600">
        {vi.auth.noAccount}{" "}
        <Link className="font-semibold text-brand-700 hover:underline" to="/register">
          {vi.auth.register}
        </Link>
      </p>
    </div>
  );
}
