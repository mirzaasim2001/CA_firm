"use client";

import { useState } from "react";
import type { ClientSummary } from "@/lib/api";

const SAMPLE_SOURCE = `[
  {"gstin":"27AAACS1234K1Z5","invoice_no":"INV/2026-27/001","invoice_date":"2026-07-05","taxable_value":100000,"total_tax":18000},
  {"gstin":"27AAACS1234K1Z5","invoice_no":"INV/2026-27/002","invoice_date":"2026-07-11","taxable_value":50000,"total_tax":9000}
]`;

const SAMPLE_TARGET = `[
  {"gstin":"27AAACS1234K1Z5","invoice_no":"inv-2026-27-001","invoice_date":"2026-07-05","taxable_value":100000,"total_tax":18000},
  {"gstin":"27AAACS1234K1Z5","invoice_no":"INV/2026-27/002","invoice_date":"2026-07-11","taxable_value":59000,"total_tax":9000}
]`;

interface ReconItem {
  id: string;
  outcome: string;
  source_row: Record<string, unknown> | null;
  target_row: Record<string, unknown> | null;
  field_diffs: Record<string, unknown> | null;
  likely_reason: string | null;
}

interface ReconResult {
  id: string;
  summary: { counts: Record<string, number>; [k: string]: unknown };
  items: ReconItem[];
}

const OUTCOME_TONE: Record<string, string> = {
  matched: "text-emerald-700 dark:text-emerald-400",
  mismatch: "text-red-700 dark:text-red-400",
  probable_match: "text-amber-700 dark:text-amber-400",
  missing_in_source: "text-violet-700 dark:text-violet-400",
  missing_in_target: "text-violet-700 dark:text-violet-400",
};

export function ReconWorkbench({ clients }: { clients: ClientSummary[] }) {
  const [clientId, setClientId] = useState(clients[0]?.id ?? "");
  const [source, setSource] = useState(SAMPLE_SOURCE);
  const [target, setTarget] = useState(SAMPLE_TARGET);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ReconResult | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    setResult(null);

    let parsedSource: unknown, parsedTarget: unknown;
    try {
      parsedSource = JSON.parse(source);
      parsedTarget = JSON.parse(target);
    } catch (e) {
      setError(`Invalid JSON: ${(e as Error).message}`);
      setBusy(false);
      return;
    }
    if (!Array.isArray(parsedSource) || !Array.isArray(parsedTarget)) {
      setError("Both sides must be JSON arrays.");
      setBusy(false);
      return;
    }

    try {
      const res = await fetch("/api/tools/reconcile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          client_id: clientId,
          kind: "gstr2b_vs_purchase",
          source: parsedSource,
          target: parsedTarget,
          explain: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) setError(data.detail ?? "Reconciliation failed");
      else setResult(data);
    } catch {
      setError("Could not reach the API");
    } finally {
      setBusy(false);
    }
  }

  if (clients.length === 0) {
    return (
      <p className="text-sm text-neutral-500 dark:text-neutral-400">
        Add a client first — reconciliation runs are stored against one.
      </p>
    );
  }

  const box =
    "w-full rounded-md border border-black/15 bg-transparent p-3 font-mono text-xs outline-none focus:border-blue-500 dark:border-white/20";

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1.5">
          <span className="text-sm font-medium">Client</span>
          <select
            value={clientId}
            onChange={(e) => setClientId(e.target.value)}
            className="rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm dark:border-white/20"
          >
            {clients.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <button
          onClick={run}
          disabled={busy}
          className="rounded-md bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-white dark:text-neutral-900"
        >
          {busy ? "Reconciling…" : "Reconcile"}
        </button>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <label className="space-y-1.5">
          <span className="text-sm font-medium">GSTR-2B (source)</span>
          <textarea
            value={source}
            onChange={(e) => setSource(e.target.value)}
            rows={8}
            spellCheck={false}
            className={box}
          />
        </label>
        <label className="space-y-1.5">
          <span className="text-sm font-medium">Purchase register (target)</span>
          <textarea
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            rows={8}
            spellCheck={false}
            className={box}
          />
        </label>
      </div>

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
          <div className="flex flex-wrap gap-4 text-sm">
            {Object.entries(result.summary.counts).map(([k, v]) => (
              <span key={k} className={OUTCOME_TONE[k] ?? ""}>
                <strong className="tabular-nums">{v}</strong>{" "}
                {k.replace(/_/g, " ")}
              </span>
            ))}
            {typeof result.summary.tax_at_risk === "number" && (
              <span className="ml-auto text-neutral-500 dark:text-neutral-400">
                tax at risk: ₹
                {(result.summary.tax_at_risk as number).toLocaleString("en-IN")}
              </span>
            )}
            <a
              href={`/api/registers/reconciliations/${result.id}/excel`}
              className="rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700"
            >
              ↓ Excel
            </a>
          </div>

          <ul className="divide-y divide-black/5 text-sm dark:divide-white/10">
            {result.items.map((item) => (
              <li key={item.id} className="py-2.5">
                <div className="flex flex-wrap items-baseline gap-x-3">
                  <span
                    className={`text-xs font-medium ${OUTCOME_TONE[item.outcome] ?? ""}`}
                  >
                    {item.outcome.replace(/_/g, " ")}
                  </span>
                  <span className="font-mono text-xs">
                    {String(
                      item.source_row?.invoice_no ??
                        item.target_row?.invoice_no ??
                        "",
                    )}
                  </span>
                </div>
                {item.field_diffs &&
                  Object.keys(item.field_diffs).length > 0 && (
                    <pre className="mt-1 overflow-x-auto rounded bg-black/5 p-2 font-mono text-[11px] dark:bg-white/10">
                      {JSON.stringify(item.field_diffs, null, 1)}
                    </pre>
                  )}
                {item.likely_reason && (
                  <p className="mt-1 text-xs text-neutral-600 dark:text-neutral-400">
                    {item.likely_reason}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
