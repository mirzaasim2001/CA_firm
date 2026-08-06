"use client";

import { useState } from "react";

interface Finding {
  severity: "high" | "medium" | "low";
  category: string;
  location: string;
  finding: string;
  evidence_needed: string | null;
}

interface ReviewResult {
  summary: string;
  findings: Finding[];
  counts: { high: number; medium: number; low: number };
}

const SEVERITY_TONE: Record<string, string> = {
  high: "bg-red-50 text-red-700 dark:bg-red-950/50 dark:text-red-300",
  medium: "bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300",
  low: "bg-neutral-100 text-neutral-600 dark:bg-neutral-800 dark:text-neutral-400",
};

const SAMPLE = `WP-12 TRADE RECEIVABLES AGEING AS AT 31-03-2027
Prepared by: ______   Date: ______
Reviewed by: (blank)

Customer            0-90d      91-180d    >180d      Total
Alpha Traders       450,000    120,000    0          570,000
Beta Exports        220,000    0          85,000     305,000
Gamma Mills         310,000    45,000     20,000     375,000
Delta Corp          150,000    0          0          150,000
TOTAL             1,130,000    165,000    105,000  1,500,000

Per trial balance as at 31-03-2027: Trade Receivables 1,412,000

Provision for doubtful debts computed at 5% on balances over 180 days: 5,250
Note: comparative figures as at 31-03-2025 reviewed and found consistent.`;

export function WorkingPaperPanel({ enabled }: { enabled: boolean }) {
  const [context, setContext] = useState("");
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ReviewResult | null>(null);

  async function review() {
    if (!content.trim()) return;
    setBusy(true);
    setError(null);
    setResult(null);

    try {
      const res = await fetch("/api/tools/working-paper-review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content, context: context || null }),
      });
      const data = await res.json();
      if (!res.ok) setError(data.detail ?? "Review failed");
      else setResult(data);
    } catch {
      setError(
        "No response from the API. On the local model this can take a minute " +
          "or two for a long paper - try again if it just timed out.",
      );
    } finally {
      setBusy(false);
    }
  }

  const field =
    "w-full rounded-md border border-black/15 bg-transparent p-3 text-xs font-mono outline-none focus:border-blue-500 dark:border-white/20";

  return (
    <div className="space-y-4">
      {!enabled && (
        <p className="text-sm text-neutral-500 dark:text-neutral-400">
          No model is available. Check <code>LLM_PROVIDER</code> in{" "}
          <code>infra/.env</code>.
        </p>
      )}

      <div className="flex items-center justify-between">
        <label className="flex-1 space-y-1.5">
          <span className="text-sm font-medium">
            Engagement context <span className="text-neutral-400">(optional)</span>
          </span>
          <input
            value={context}
            onChange={(e) => setContext(e.target.value)}
            placeholder="Statutory audit of Sharma Textiles Pvt Ltd, FY 2026-27"
            className="w-full rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-white/20"
          />
        </label>
        <button
          onClick={() => setContent(SAMPLE)}
          className="ml-3 shrink-0 self-end rounded-md border border-black/15 px-2.5 py-2 text-xs text-neutral-600 hover:bg-black/5 dark:border-white/20 dark:text-neutral-400 dark:hover:bg-white/10"
        >
          Load sample
        </button>
      </div>

      <label className="block space-y-1.5">
        <span className="text-sm font-medium">Working paper</span>
        <textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          rows={10}
          spellCheck={false}
          placeholder="Paste the working paper's text here…"
          className={field}
        />
      </label>

      <button
        onClick={review}
        disabled={busy || !enabled || !content.trim()}
        className="rounded-md bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-white dark:text-neutral-900"
      >
        {busy ? "Reviewing…" : "Review"}
      </button>

      {error && (
        <p
          role="alert"
          className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/50 dark:text-red-300"
        >
          {error}
        </p>
      )}

      {result && (
        <div className="space-y-3">
          <p className="text-sm text-neutral-600 dark:text-neutral-400">
            {result.summary}
          </p>
          <div className="flex gap-4 text-sm">
            <span className="text-red-600 dark:text-red-400">
              {result.counts.high} high
            </span>
            <span className="text-amber-600 dark:text-amber-400">
              {result.counts.medium} medium
            </span>
            <span className="text-neutral-500 dark:text-neutral-400">
              {result.counts.low} low
            </span>
          </div>

          {result.findings.length === 0 ? (
            <p className="text-sm text-neutral-500 dark:text-neutral-400">
              No findings — this is a first-pass mechanical check only, not a
              full review.
            </p>
          ) : (
            <ul className="divide-y divide-black/5 dark:divide-white/10">
              {result.findings.map((f, i) => (
                <li key={i} className="space-y-1 py-2.5 text-sm">
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${SEVERITY_TONE[f.severity]}`}
                    >
                      {f.severity}
                    </span>
                    <span className="text-xs text-neutral-500 dark:text-neutral-400">
                      {f.category.replace(/_/g, " ")}
                    </span>
                    <span className="text-xs font-medium">{f.location}</span>
                  </div>
                  <p>{f.finding}</p>
                  {f.evidence_needed && (
                    <p className="text-xs text-neutral-500 dark:text-neutral-400">
                      Would confirm with: {f.evidence_needed}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
