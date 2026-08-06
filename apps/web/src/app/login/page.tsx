"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

function AuthForm() {
  const router = useRouter();
  const params = useSearchParams();

  // Null until we've asked the API whether a user exists, so the form doesn't
  // flash the wrong mode on first paint.
  const [firstRun, setFirstRun] = useState<boolean | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch("/api/auth/state")
      .then((r) => r.json())
      .then((d) => setFirstRun(!d.initialised))
      .catch(() => setFirstRun(false));
  }, []);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);

    try {
      if (firstRun) {
        const res = await fetch("/api/auth/bootstrap", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            email,
            password,
            full_name: fullName || email,
          }),
        });
        if (!res.ok) {
          const data = await res.json().catch(() => ({}));
          setError(data.detail ?? "Could not create the account");
          return;
        }
      }

      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      const data = await res.json().catch(() => ({}));

      if (!res.ok) {
        setError(data.detail ?? "Sign in failed");
        return;
      }

      router.replace(params.get("next") || "/");
      router.refresh();
    } catch {
      setError("Cannot reach the API. Is the stack running?");
    } finally {
      setBusy(false);
    }
  }

  const field =
    "w-full rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-white/20";

  return (
    <form
      onSubmit={onSubmit}
      className="w-full max-w-sm space-y-5 rounded-xl border border-black/10 bg-white p-8 dark:border-white/15 dark:bg-neutral-900"
    >
      <div className="space-y-1">
        <h1 className="text-xl font-semibold tracking-tight">CA Workbench</h1>
        <p className="text-sm text-neutral-500 dark:text-neutral-400">
          {firstRun === null
            ? " "
            : firstRun
              ? "First run — create your account"
              : "Sign in to your practice"}
        </p>
      </div>

      {firstRun && (
        <label className="block space-y-1.5">
          <span className="text-sm font-medium">Your name</span>
          <input
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            autoComplete="name"
            className={field}
          />
        </label>
      )}

      <label className="block space-y-1.5">
        <span className="text-sm font-medium">Email</span>
        <input
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          autoComplete="username"
          required
          className={field}
        />
      </label>

      <label className="block space-y-1.5">
        <span className="text-sm font-medium">Password</span>
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete={firstRun ? "new-password" : "current-password"}
          required
          minLength={firstRun ? 8 : undefined}
          className={field}
        />
        {firstRun && (
          <span className="block text-xs text-neutral-500 dark:text-neutral-400">
            At least 8 characters.
          </span>
        )}
      </label>

      {error && (
        <p
          role="alert"
          className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/50 dark:text-red-300"
        >
          {error}
        </p>
      )}

      <button
        type="submit"
        disabled={busy || firstRun === null}
        className="w-full rounded-md bg-neutral-900 px-4 py-2 text-sm font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50 dark:bg-white dark:text-neutral-900"
      >
        {busy ? "Working…" : firstRun ? "Create account" : "Sign in"}
      </button>
    </form>
  );
}

export default function LoginPage() {
  return (
    <main className="flex min-h-screen flex-1 items-center justify-center p-6">
      <Suspense>
        <AuthForm />
      </Suspense>
    </main>
  );
}
