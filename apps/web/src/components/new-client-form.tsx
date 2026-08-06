"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

const ENTITIES = [
  ["individual", "Individual"],
  ["huf", "HUF"],
  ["partnership", "Partnership"],
  ["llp", "LLP"],
  ["private_limited", "Private Limited"],
  ["public_limited", "Public Limited"],
  ["trust", "Trust"],
  ["society", "Society"],
  ["aop_boi", "AOP/BOI"],
] as const;

const SCHEMES = [
  ["regular_monthly", "Regular (monthly)"],
  ["qrmp", "QRMP (quarterly)"],
  ["composition", "Composition"],
] as const;

export function NewClientForm() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [entity, setEntity] = useState<string>("individual");
  const [pan, setPan] = useState("");
  const [gstRegistered, setGstRegistered] = useState(false);
  const [gstScheme, setGstScheme] = useState<string>("regular_monthly");
  const [stateGroup, setStateGroup] = useState<"X" | "Y">("Y");
  const [deductsTds, setDeductsTds] = useState(false);
  const [taxAudit, setTaxAudit] = useState(false);
  const [hasPayroll, setHasPayroll] = useState(false);

  if (!open) {
    return (
      <button
        onClick={() => setOpen(true)}
        className="rounded-md border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10"
      >
        + New client
      </button>
    );
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/clients", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          entity,
          pan: pan || null,
          gst_registered: gstRegistered,
          // The API rejects a scheme without registration and vice versa.
          gst_scheme: gstRegistered ? gstScheme : "unregistered",
          gst_state_group: gstRegistered && gstScheme === "qrmp" ? stateGroup : null,
          deducts_tds: deductsTds,
          tax_audit: taxAudit,
          has_payroll: hasPayroll,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        setError(data.detail ?? "Could not save");
        return;
      }
      // Populate this client's filings immediately.
      await fetch("/api/filings/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      setName("");
      setPan("");
      setOpen(false);
      router.refresh();
    } catch {
      setError("Could not reach the API");
    } finally {
      setBusy(false);
    }
  }

  const field =
    "w-full rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-white/20";
  const check = "flex items-center gap-2 text-sm";

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="space-y-1.5 sm:col-span-2">
          <span className="text-sm font-medium">Name</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
            className={field}
          />
        </label>
        <label className="space-y-1.5">
          <span className="text-sm font-medium">Entity</span>
          <select
            value={entity}
            onChange={(e) => setEntity(e.target.value)}
            className={field}
          >
            {ENTITIES.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1.5">
          <span className="text-sm font-medium">PAN</span>
          <input
            value={pan}
            onChange={(e) => setPan(e.target.value.toUpperCase())}
            maxLength={10}
            className={field}
          />
        </label>
      </div>

      <fieldset className="space-y-3 rounded-md border border-black/10 p-3 dark:border-white/15">
        <legend className="px-1 text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
          Compliance profile — this decides what gets generated
        </legend>

        <div className="flex flex-wrap gap-x-6 gap-y-2">
          <label className={check}>
            <input
              type="checkbox"
              checked={gstRegistered}
              onChange={(e) => setGstRegistered(e.target.checked)}
            />
            GST registered
          </label>
          <label className={check}>
            <input
              type="checkbox"
              checked={deductsTds}
              onChange={(e) => setDeductsTds(e.target.checked)}
            />
            Deducts TDS
          </label>
          <label className={check}>
            <input
              type="checkbox"
              checked={taxAudit}
              onChange={(e) => setTaxAudit(e.target.checked)}
            />
            Tax audit
          </label>
          <label className={check}>
            <input
              type="checkbox"
              checked={hasPayroll}
              onChange={(e) => setHasPayroll(e.target.checked)}
            />
            PF/ESI payroll
          </label>
        </div>

        {gstRegistered && (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="text-sm font-medium">GST scheme</span>
              <select
                value={gstScheme}
                onChange={(e) => setGstScheme(e.target.value)}
                className={field}
              >
                {SCHEMES.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            {gstScheme === "qrmp" && (
              <label className="space-y-1.5">
                <span className="text-sm font-medium">State group</span>
                <select
                  value={stateGroup}
                  onChange={(e) => setStateGroup(e.target.value as "X" | "Y")}
                  className={field}
                >
                  <option value="X">X — GSTR-3B due 22nd</option>
                  <option value="Y">Y — GSTR-3B due 24th</option>
                </select>
              </label>
            )}
          </div>
        )}
      </fieldset>

      {error && (
        <p
          role="alert"
          className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/50 dark:text-red-300"
        >
          {error}
        </p>
      )}

      <div className="flex gap-2">
        <button
          type="submit"
          disabled={busy}
          className="rounded-md bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-white dark:text-neutral-900"
        >
          {busy ? "Saving…" : "Save & generate calendar"}
        </button>
        <button
          type="button"
          onClick={() => setOpen(false)}
          className="rounded-md border border-black/15 px-4 py-2 text-sm dark:border-white/20"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
