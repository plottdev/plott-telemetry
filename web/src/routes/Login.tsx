import { useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { type SubmitEvent, useState } from "react";
import { ApiError, api, requireData } from "../api/client";
import { authMe } from "../api/queries";
import { BrandLogo } from "../components/ui/BrandLogo";

export function Login() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { days } = useSearch({ from: "__root__" });
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function signIn(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const token = new FormData(form).get("token");
    if (pending || typeof token !== "string" || !token) return;

    setPending(true);
    setError("");
    try {
      requireData(await api.POST("/v1/auth/session", { body: { token } }));
      form.reset();
      await queryClient.invalidateQueries(authMe());
      const session = await queryClient.fetchQuery(authMe());
      if (!session) {
        setError(
          "The session cookie could not be saved. Check your browser settings.",
        );
        return;
      }
      await navigate({ to: "/", search: { days }, replace: true });
    } catch (error) {
      setError(
        error instanceof ApiError && error.status === 401
          ? "Invalid admin API token."
          : "Could not sign in. Please try again.",
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center px-6 py-12">
      <section className="island-card w-full max-w-sm p-8">
        <BrandLogo className="mb-6" />
        <h1
          className="mb-6 text-2xl font-semibold tracking-tight"
          style={{ fontFamily: "var(--font-display)" }}
        >
          Sign in
        </h1>
        <form className="grid gap-3" method="post" onSubmit={signIn}>
          <label className="text-sm font-medium" htmlFor="admin-token">
            Admin API token
          </label>
          <input
            id="admin-token"
            className="control w-full"
            name="token"
            type="password"
            autoComplete="current-password"
            required
            disabled={pending}
          />
          {error && (
            <p className="text-sm text-danger" role="alert">
              {error}
            </p>
          )}
          <button
            className="control primary mt-2"
            type="submit"
            disabled={pending}
          >
            {pending ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}
