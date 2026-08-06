"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

export function MarkFiledButton({ id, status }: { id: string; status: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  if (status === "filed") {
    return (
      <span className="text-xs text-emerald-600 dark:text-emerald-400">
        filed
      </span>
    );
  }

  async function onClick() {
    setBusy(true);
    // filed_on is filled in server-side when omitted.
    await fetch(`/api/filings/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: "filed" }),
    });
    setBusy(false);
    router.refresh();
  }

  return (
    <button
      onClick={onClick}
      disabled={busy}
      className="rounded border border-black/15 px-2 py-1 text-xs transition-colors hover:bg-black/5 disabled:opacity-50 dark:border-white/20 dark:hover:bg-white/10"
    >
      {busy ? "…" : "Mark filed"}
    </button>
  );
}
