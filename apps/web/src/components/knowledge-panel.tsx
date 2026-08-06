"use client";

import { useEffect, useState } from "react";

interface KbDoc {
  id: string;
  title: string;
  source: string | null;
  citation: string | null;
  chunks: number;
}

export function KnowledgePanel() {
  const [docs, setDocs] = useState<KbDoc[] | null>(null);
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [citation, setCitation] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    const res = await fetch("/api/tools/knowledge");
    if (res.ok) setDocs(await res.json());
  }

  useEffect(() => {
    load();
  }, []);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/tools/knowledge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title,
          body,
          source: "sop",
          citation: citation || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail ?? "Could not save");
        return;
      }
      setTitle("");
      setCitation("");
      setBody("");
      setOpen(false);
      await load();
    } catch {
      setError("Could not reach the API");
    } finally {
      setBusy(false);
    }
  }

  const field =
    "w-full rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-white/20";

  return (
    <div className="space-y-4">
      <p className="text-sm text-neutral-500 dark:text-neutral-400">
        The knowledge assistant only answers from what you add here — it never
        falls back on general knowledge for compliance questions.
      </p>

      {docs !== null && (
        <ul className="divide-y divide-black/5 text-sm dark:divide-white/10">
          {docs.length === 0 && (
            <li className="py-2 text-neutral-500 dark:text-neutral-400">
              Nothing indexed yet.
            </li>
          )}
          {docs.map((d) => (
            <li key={d.id} className="flex items-baseline justify-between py-2">
              <span>
                {d.title}
                {d.citation && (
                  <span className="text-neutral-500 dark:text-neutral-400">
                    {" "}
                    — {d.citation}
                  </span>
                )}
              </span>
              <span className="text-xs text-neutral-400">
                {d.chunks} chunk{d.chunks === 1 ? "" : "s"}
              </span>
            </li>
          ))}
        </ul>
      )}

      {!open ? (
        <button
          onClick={() => setOpen(true)}
          className="rounded-md border border-black/15 px-3 py-1.5 text-sm transition-colors hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10"
        >
          + Add SOP or reference material
        </button>
      ) : (
        <form onSubmit={onSubmit} className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5">
              <span className="text-sm font-medium">Title</span>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="SOP: Monthly GST return preparation"
                required
                className={field}
              />
            </label>
            <label className="space-y-1.5">
              <span className="text-sm font-medium">
                Citation <span className="text-neutral-400">(optional)</span>
              </span>
              <input
                value={citation}
                onChange={(e) => setCitation(e.target.value)}
                placeholder="Internal SOP GST-01"
                className={field}
              />
            </label>
          </div>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Content</span>
            <textarea
              value={body}
              onChange={(e) => setBody(e.target.value)}
              rows={6}
              required
              placeholder="Write the procedure or reference material in plain text…"
              className={field}
            />
          </label>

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
              {busy ? "Saving…" : "Save"}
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
      )}
    </div>
  );
}
