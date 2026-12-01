import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Link,
  Navigate,
  Outlet,
  useNavigate,
  useSearch,
} from "@tanstack/react-router";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import { authMe } from "../api/queries";
import { periods, validateDays } from "./period";

const tabs = [
  { to: "/", label: "Overview" },
  { to: "/tools", label: "MCP Tools" },
  { to: "/commands", label: "CLI Commands" },
  { to: "/environment", label: "Environment" },
  { to: "/ingest", label: "Ingest Health" },
] as const;

export function Dashboard() {
  const session = useQuery(authMe());
  const { days } = useSearch({ from: "__root__" });

  if (session.isPending) {
    return (
      <main className="p-6">
        <p role="status">Checking session…</p>
      </main>
    );
  }
  if (session.isError) {
    return (
      <main className="space-y-3 p-6">
        <p role="alert">Could not check your session.</p>
        <button
          className="control"
          type="button"
          onClick={() => session.refetch()}
        >
          Try again
        </button>
      </main>
    );
  }
  if (!session.data) {
    return <Navigate to="/login" search={{ days }} replace />;
  }

  return <DashboardShell />;
}

function DashboardShell() {
  const { days } = useSearch({ from: "__root__" });
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function signOut() {
    setPending(true);
    setError("");
    try {
      const { response } = await api.DELETE("/v1/auth/session");
      if (!response.ok && response.status !== 401) {
        throw new ApiError(response.status);
      }
      await navigate({ to: "/login", search: { days }, replace: true });
      queryClient.clear();
    } catch {
      setError("Could not sign out. Please try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="min-h-dvh md:grid md:grid-cols-[14rem_minmax(0,1fr)]">
      <aside className="border-b border-line bg-surface p-5 md:border-r md:border-b-0 md:p-6">
        <p className="brand mb-4 md:mb-8">Plott Telemetry</p>
        <nav className="flex flex-wrap gap-1 md:grid" aria-label="Dashboard">
          {tabs.map(({ to, label }) => (
            <Link
              key={to}
              to={to}
              search={{ days }}
              activeOptions={{ exact: true }}
              className="tab"
            >
              {label}
            </Link>
          ))}
        </nav>
      </aside>

      <div>
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-5 py-3 md:px-8">
          <div className="flex items-center gap-3">
            <label className="text-sm text-muted" htmlFor="period">
              Period
            </label>
            <select
              className="control font-mono"
              id="period"
              value={days}
              onChange={(event) => {
                const days = validateDays(Number(event.currentTarget.value));
                void navigate({
                  to: ".",
                  search: { days },
                  resetScroll: false,
                });
              }}
            >
              {periods.map((days) => (
                <option key={days} value={days}>
                  {days}d
                </option>
              ))}
            </select>
          </div>
          <button
            className="control"
            type="button"
            onClick={signOut}
            disabled={pending}
          >
            {pending ? "Signing out…" : "Sign out"}
          </button>
        </header>
        <main className="mx-auto max-w-7xl px-5 py-8 md:px-8">
          {error && (
            <p className="mb-4 text-sm text-danger" role="alert">
              {error}
            </p>
          )}
          <Outlet />
        </main>
      </div>
    </div>
  );
}

export function Placeholder({ title }: { title: string }) {
  return (
    <section aria-labelledby="dashboard-title">
      <h1
        id="dashboard-title"
        className="mb-5 text-3xl font-semibold tracking-tight"
      >
        {title}
      </h1>
      <p className="rounded-lg border border-line bg-surface p-6 text-sm text-muted">
        Analytics for this view are in development.
      </p>
    </section>
  );
}
