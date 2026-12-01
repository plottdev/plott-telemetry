import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Link,
  Navigate,
  Outlet,
  useNavigate,
  useSearch,
} from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { ApiError, api } from "../api/client";
import { authMe } from "../api/queries";
import { ErrorBanner, LoadingSkeleton } from "../components/ui/QueryStates";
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
  const queryClient = useQueryClient();
  const { days } = useSearch({ from: "__root__" });

  useEffect(() => {
    if (session.data === null)
      queryClient.removeQueries({ queryKey: ["stats"] });
  }, [session.data, queryClient]);

  if (session.isPending) {
    return (
      <main className="p-6">
        <LoadingSkeleton message="Checking session…" />
      </main>
    );
  }
  if (session.isError) {
    return (
      <main className="p-6">
        <ErrorBanner
          message="Could not check your session."
          retry={() => void session.refetch()}
        />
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
        <p className="brand mb-4 md:mb-9">
          <span className="brand-mark" aria-hidden="true" />
          Plott Telemetry
        </p>
        <nav className="flex flex-wrap gap-1.5 md:grid" aria-label="Dashboard">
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

      <div className="min-w-0">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-5 py-3 md:px-8">
          <div className="flex items-center gap-3">
            <label className="text-sm text-muted" htmlFor="period">
              Period
            </label>
            <select
              className="control period-control"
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
                  Last {days} days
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
        <main className="mx-auto max-w-7xl px-5 py-6 md:px-8 md:py-9">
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
