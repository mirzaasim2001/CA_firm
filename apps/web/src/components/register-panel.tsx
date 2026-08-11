"use client";

import { useState } from "react";
import type { ClientSummary } from "@/lib/api";

interface Invoice {
  source_file: string;
  party_name: string | null;
  gstin: string | null;
  invoice_no: string | null;
  invoice_date: string | null;
  taxable_value: number | null;
  cgst: number | null;
  sgst: number | null;
  igst: number | null;
  total_value: number | null;
  confidence: number | null;
  used_ocr: boolean;
  issues: string[];
}

interface Batch {
  id: string;
  kind: string;
  invoice_count: number;
  summary: {
    invoices?: number;
    clean?: number;
    with_issues?: number;
    taxable_value?: number;
    total_tax?: number;
    total_value?: number;
  } | null;
  invoices: Invoice[];
}

const money = (n: number | null | undefined) =>
  n == null ? "" : n.toLocaleString("en-IN", { minimumFractionDigits: 2 });

export function RegisterPanel({
  clients,
  enabled,
}: {
  clients: ClientSummary[];
  enabled: boolean;
}) {
  const [clientId, setClientId] = useState(clients[0]?.id ?? "");
  const [kind, setKind] = useState<"purchase" | "sales">("purchase");
  const [files, setFiles] = useState<FileList | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [batch, setBatch] = useState<Batch | null>(null);

  if (clients.length === 0) {
    return (
      <p className="text-sm text-neutral-500 dark:text-neutral-400">
        Add a client first — registers are stored against one.
      </p>
    );
  }

  async function upload() {
    if (!files?.length) return;
    setBusy(true);
    setError(null);
    setBatch(null);

    const form = new FormData();
    form.set("client_id", clientId);
    form.set("kind", kind);
    for (const file of Array.from(files)) form.append("files", file);

    try {
      const res = await fetch("/api/registers", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) setError(data.detail ?? "Extraction failed");
      else setBatch(data);
    } catch {
      setError(
        "No response from the API. On the local model each invoice takes a " +
          "minute or two — a large batch can run for a while.",
      );
    } finally {
      setBusy(false);
    }
  }

  const s = batch?.summary ?? {};
  const flagged = batch?.invoices.filter((i) => i.issues.length > 0) ?? [];

  return (
    <div className="space-y-4">
      <p className="text-sm text-neutral-500 dark:text-neutral-400">
        Upload a batch of invoices — PDFs, scans or phone photos — and get a
        formatted register back. Every invoice is checked: the GSTIN&apos;s
        check digit, whether the invoice foots, and whether the tax split makes
        sense. Anything that fails is separated onto its own sheet.
      </p>

      {!enabled && (
        <p className="text-sm text-neutral-500 dark:text-neutral-400">
          No model is available. Check <code>LLM_PROVIDER</code> in{" "}
          <code>infra/.env</code>.
        </p>
      )}

      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1.5">
          <span className="text-sm font-medium">Client</span>
          <select
            value={clientId}
            onChange={(e) => setClientId(e.target.value)}
            className="block rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm dark:border-white/20"
          >
            {clients.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>

        <label className="space-y-1.5">
          <span className="text-sm font-medium">Register</span>
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as "purchase" | "sales")}
            className="block rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm dark:border-white/20"
          >
            <option value="purchase">Purchase (ITC)</option>
            <option value="sales">Sales (GSTR-1)</option>
          </select>
        </label>

        <input
          type="file"
          multiple
          accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.xlsx,.csv"
          onChange={(e) => setFiles(e.target.files)}
          disabled={!enabled}
          className="text-sm file:mr-3 file:rounded-md file:border file:border-black/15 file:bg-transparent file:px-3 file:py-1.5 file:text-sm dark:file:border-white/20"
        />

        <button
          onClick={upload}
          disabled={busy || !enabled || !files?.length}
          className="rounded-md bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-white dark:text-neutral-900"
        >
          {busy
            ? `Reading ${files?.length ?? 0} file${files?.length === 1 ? "" : "s"}…`
            : "Build register"}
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

      {batch && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
            <span>
              <strong className="tabular-nums">{s.invoices ?? 0}</strong>{" "}
              invoices
            </span>
            <span className="text-emerald-700 dark:text-emerald-400">
              <strong className="tabular-nums">{s.clean ?? 0}</strong> clean
            </span>
            {(s.with_issues ?? 0) > 0 && (
              <span className="text-red-700 dark:text-red-400">
                <strong className="tabular-nums">{s.with_issues}</strong> need
                review
              </span>
            )}
            <span className="text-neutral-500 dark:text-neutral-400">
              Taxable ₹{money(s.taxable_value)} · Tax ₹{money(s.total_tax)}
            </span>
            <a
              href={`/api/registers/${batch.id}/excel`}
              className="ml-auto rounded-md bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-700"
            >
              ↓ Download Excel
            </a>
          </div>

          {flagged.length > 0 && (
            <div className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
              <strong>{flagged.length}</strong> invoice
              {flagged.length === 1 ? "" : "s"} failed a check — verify against
              the original before claiming ITC. Details are on the &ldquo;Needs
              review&rdquo; sheet of the Excel.
            </div>
          )}

          <div className="max-h-96 overflow-auto">
            <table className="w-full min-w-[880px] text-xs">
              <thead className="sticky top-0 bg-white dark:bg-neutral-900">
                <tr className="text-left uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                  <th className="px-2 py-1.5 font-medium">Party</th>
                  <th className="px-2 py-1.5 font-medium">GSTIN</th>
                  <th className="px-2 py-1.5 font-medium">Invoice</th>
                  <th className="px-2 py-1.5 font-medium">Date</th>
                  <th className="px-2 py-1.5 text-right font-medium">Taxable</th>
                  <th className="px-2 py-1.5 text-right font-medium">Tax</th>
                  <th className="px-2 py-1.5 text-right font-medium">Total</th>
                  <th className="px-2 py-1.5 font-medium">Issues</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-black/5 dark:divide-white/10">
                {batch.invoices.map((inv, i) => {
                  const tax =
                    (inv.cgst ?? 0) + (inv.sgst ?? 0) + (inv.igst ?? 0);
                  return (
                    <tr
                      key={i}
                      className={
                        inv.issues.length
                          ? "bg-amber-50/60 dark:bg-amber-950/20"
                          : ""
                      }
                    >
                      <td className="max-w-[180px] truncate px-2 py-1.5">
                        {inv.party_name ?? inv.source_file}
                      </td>
                      <td className="px-2 py-1.5 font-mono">{inv.gstin}</td>
                      <td className="px-2 py-1.5">{inv.invoice_no}</td>
                      <td className="whitespace-nowrap px-2 py-1.5">
                        {inv.invoice_date}
                      </td>
                      <td className="px-2 py-1.5 text-right tabular-nums">
                        {money(inv.taxable_value)}
                      </td>
                      <td className="px-2 py-1.5 text-right tabular-nums">
                        {tax ? money(tax) : ""}
                      </td>
                      <td className="px-2 py-1.5 text-right tabular-nums">
                        {money(inv.total_value)}
                      </td>
                      <td className="max-w-[280px] px-2 py-1.5 text-red-700 dark:text-red-400">
                        {inv.issues.join("; ")}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
