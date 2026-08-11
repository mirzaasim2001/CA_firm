"use client";

import { useState } from "react";
import type { ClientSummary } from "@/lib/api";

interface Txn {
  row_index: number;
  txn_date: string | null;
  description: string | null;
  debit: number | null;
  credit: number | null;
  balance: number | null;
  confidence: number | null;
}

interface Statement {
  id: string;
  bank_name: string | null;
  account_masked: string | null;
  opening_balance: number | null;
  closing_balance: number | null;
  status: string;
  balance_check_ok: boolean | null;
  used_ocr: boolean;
  error: string | null;
  transaction_count: number;
  transactions: Txn[];
}

export function BankUpload({
  clients,
  enabled,
  ocr,
}: {
  clients: ClientSummary[];
  enabled: boolean;
  ocr: boolean;
}) {
  const [clientId, setClientId] = useState(clients[0]?.id ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Statement | null>(null);

  if (clients.length === 0) {
    return (
      <p className="text-sm text-neutral-500 dark:text-neutral-400">
        Add a client first.
      </p>
    );
  }

  async function upload() {
    if (!file) return;
    setBusy(true);
    setError(null);
    setResult(null);

    const form = new FormData();
    form.set("client_id", clientId);
    form.set("file", file);

    try {
      const res = await fetch("/api/tools/bank-statements", {
        method: "POST",
        body: form,
      });
      const data = await res.json();
      if (!res.ok) setError(data.detail ?? "Parsing failed");
      else setResult(data);
    } catch {
      setError("Could not reach the API");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      {!enabled && (
        <p className="text-sm text-neutral-500 dark:text-neutral-400">
          No model is available. Check <code>LLM_PROVIDER</code> in{" "}
          <code>infra/.env</code> — for Ollama, make sure the model is pulled.
        </p>
      )}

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

        <input
          type="file"
          accept={ocr ? ".pdf,.csv,.xlsx,.xlsm,.txt,.png,.jpg,.jpeg,.tif,.tiff" : ".pdf,.csv,.xlsx,.xlsm,.txt"}
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          disabled={!enabled}
          className="text-sm file:mr-3 file:rounded-md file:border file:border-black/15 file:bg-transparent file:px-3 file:py-1.5 file:text-sm dark:file:border-white/20"
        />

        <button
          onClick={upload}
          disabled={busy || !file || !enabled}
          className="rounded-md bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-white dark:text-neutral-900"
        >
          {busy ? "Parsing…" : "Parse"}
        </button>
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
        <div className="space-y-3 text-sm">
          <div className="flex flex-wrap gap-x-6 gap-y-1">
            <span>{result.bank_name ?? "Bank not identified"}</span>
            <span className="text-neutral-500 dark:text-neutral-400">
              {result.account_masked ?? "account unknown"}
            </span>
            <span className="tabular-nums text-neutral-500 dark:text-neutral-400">
              {result.transaction_count} rows
            </span>
            <a
              href={`/api/registers/bank-statements/${result.id}/excel`}
              className="ml-auto rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700"
            >
              ↓ Excel
            </a>
            {result.used_ocr && (
              <span className="rounded bg-violet-50 px-1.5 py-0.5 text-[11px] font-medium text-violet-700 dark:bg-violet-950/50 dark:text-violet-300">
                read by OCR — check figures
              </span>
            )}
          </div>

          {result.balance_check_ok === false ? (
            <p className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              Held for review — {result.error}
            </p>
          ) : result.balance_check_ok ? (
            <p className="text-xs text-emerald-700 dark:text-emerald-400">
              Rows foot to the stated closing balance.
              {result.error ? ` ${result.error}` : ""}
            </p>
          ) : (
            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              {result.error ?? "Balance check not possible."}
            </p>
          )}

          <div className="max-h-80 overflow-auto">
            <table className="w-full min-w-[560px] text-xs">
              <thead className="sticky top-0 bg-white dark:bg-neutral-900">
                <tr className="text-left uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                  <th className="px-2 py-1.5 font-medium">Date</th>
                  <th className="px-2 py-1.5 font-medium">Description</th>
                  <th className="px-2 py-1.5 text-right font-medium">Debit</th>
                  <th className="px-2 py-1.5 text-right font-medium">Credit</th>
                  <th className="px-2 py-1.5 text-right font-medium">Balance</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-black/5 dark:divide-white/10">
                {result.transactions.map((t) => (
                  <tr
                    key={t.row_index}
                    // Low-confidence rows are the ones worth a human's eyes.
                    className={
                      (t.confidence ?? 1) < 0.8
                        ? "bg-amber-50/60 dark:bg-amber-950/20"
                        : ""
                    }
                  >
                    <td className="whitespace-nowrap px-2 py-1.5">
                      {t.txn_date ?? "—"}
                    </td>
                    <td className="max-w-xs truncate px-2 py-1.5">
                      {t.description}
                    </td>
                    <td className="px-2 py-1.5 text-right tabular-nums">
                      {t.debit?.toLocaleString("en-IN") ?? ""}
                    </td>
                    <td className="px-2 py-1.5 text-right tabular-nums">
                      {t.credit?.toLocaleString("en-IN") ?? ""}
                    </td>
                    <td className="px-2 py-1.5 text-right tabular-nums text-neutral-500 dark:text-neutral-400">
                      {t.balance?.toLocaleString("en-IN") ?? ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
