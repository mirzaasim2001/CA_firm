"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/**
 * Regenerating is idempotent server-side, so this is safe to press repeatedly -
 * existing filings (including ones already marked filed) are left alone.
 */
export function GenerateButton() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);

  async function onClick() {
    setBusy(true);
    setResult(null);
    try {
      const res = await fetch("/api/filings/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const data = await res.json();
      setResult(
        res.ok
          ? `${data.created} added, ${data.skipped_existing} already there`
          : (data.detail ?? "Failed"),
      );
      router.refresh();
    } catch {
      setResult("Could not reach the API");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex items-center gap-3">
      {result && (
        <span className="text-xs text-neutral-500 dark:text-neutral-400">
          {result}
        </span>
      )}
      <button
        onClick={onClick}
        disabled={busy}
        className="rounded-md border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 disabled:opacity-50 dark:border-white/20 dark:hover:bg-white/10"
      >
        {busy ? "Generating…" : "Refresh calendar"}
      </button>
    </div>
  );
}
