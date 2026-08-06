"use client";

import { useState } from "react";

interface Citation {
  title: string;
  citation: string | null;
  snippet: string | null;
}

interface AskResult {
  answer: string;
  grounded: boolean;
  citations: Citation[];
}

const SAMPLE_QUESTIONS = [
  "When is the Q4 TDS return due?",
  "What is our procedure for monthly GST return preparation?",
];

export function AskPanel() {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AskResult | null>(null);

  async function ask(q: string) {
    if (!q.trim()) return;
    setBusy(true);
    setError(null);
    setResult(null);

    try {
      const res = await fetch("/api/tools/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q.trim() }),
      });
      const data = await res.json();
      if (!res.ok) setError(data.detail ?? "Could not get an answer");
      else setResult(data);
    } catch {
      setError(
        "No response from the API. If you're on the local model this can take " +
          "a couple of minutes on a cold start - try again in a moment.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        {SAMPLE_QUESTIONS.map((q) => (
          <button
            key={q}
            onClick={() => setQuestion(q)}
            className="rounded-full border border-black/15 px-2.5 py-1 text-xs text-neutral-600 transition-colors hover:bg-black/5 dark:border-white/20 dark:text-neutral-400 dark:hover:bg-white/10"
          >
            {q}
          </button>
        ))}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          ask(question);
        }}
        className="flex gap-2"
      >
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about a procedure or a filing deadline you've documented…"
          className="flex-1 rounded-md border border-black/15 bg-transparent px-3 py-2 text-sm outline-none focus:border-blue-500 dark:border-white/20"
        />
        <button
          type="submit"
          disabled={busy || !question.trim()}
          className="shrink-0 rounded-md bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-white dark:text-neutral-900"
        >
          {busy ? "Thinking…" : "Ask"}
        </button>
      </form>

      {error && (
        <p
          role="alert"
          className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700 dark:bg-red-950/50 dark:text-red-300"
        >
          {error}
        </p>
      )}

      {result && (
        <div className="space-y-3 rounded-md border border-black/10 p-4 dark:border-white/15">
          {!result.grounded && (
            <p className="text-xs font-medium text-amber-700 dark:text-amber-400">
              Nothing in the knowledge base covers this — add the relevant SOP
              below and ask again.
            </p>
          )}
          <p className="whitespace-pre-wrap text-sm leading-relaxed">
            {result.answer}
          </p>
          {result.citations.length > 0 && (
            <div className="space-y-2 border-t border-black/5 pt-3 dark:border-white/10">
              <p className="text-xs font-medium uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                Sources
              </p>
              {result.citations.map((c, i) => (
                <div key={i} className="text-xs">
                  <span className="font-medium">{c.title}</span>
                  {c.citation && (
                    <span className="text-neutral-500 dark:text-neutral-400">
                      {" "}
                      — {c.citation}
                    </span>
                  )}
                  {c.snippet && (
                    <p className="mt-0.5 text-neutral-500 dark:text-neutral-400">
                      &ldquo;{c.snippet}…&rdquo;
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
