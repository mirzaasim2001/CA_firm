import { redirect } from "next/navigation";
import { api, ApiError, type ClientSummary, type ToolsStatus } from "@/lib/api";
import { Card, Shell } from "@/components/shell";
import { ReconWorkbench } from "@/components/recon-workbench";
import { BankUpload } from "@/components/bank-upload";
import { RegisterPanel } from "@/components/register-panel";
import { AskPanel } from "@/components/ask-panel";
import { KnowledgePanel } from "@/components/knowledge-panel";
import { WorkingPaperPanel } from "@/components/working-paper-panel";

export const dynamic = "force-dynamic";

const TOOLS = [
  {
    key: "register_builder",
    name: "Documents → Excel register",
    blurb:
      "Upload a pile of invoices — PDFs, scans, phone photos — and get a purchase or sales register as a formatted spreadsheet. Every invoice is validated: GSTIN check digit, whether it foots, and whether the tax split is consistent. Rows that fail land on their own sheet.",
  },
  {
    key: "bank_parser",
    name: "Bank statement parser",
    blurb:
      "PDF/CSV/XLSX — plus scans and phone photos via OCR — from any bank into one normalised transaction schema. Parsed rows are footed against the stated closing balance, and debit/credit direction is corrected from the running balance. Anything that still doesn't reconcile is held for review rather than presented as clean.",
  },
  {
    key: "reconciliation",
    name: "GST reconciliation",
    blurb:
      "GSTR-2B against the purchase register. Matching is deterministic in three passes (exact, probable, unmatched) so the result is defensible; the model only writes the plain-English reason for a mismatch already found and quantified.",
  },
  {
    key: "ask",
    name: "Knowledge assistant",
    blurb:
      "Answers from your own indexed SOPs and reference material, with citations. Refuses to answer when nothing is retrieved rather than guessing at a deadline.",
  },
  {
    key: "working_paper_review",
    name: "Working-paper review",
    blurb:
      "First-pass check for casting errors, schedules that don't agree, missing sign-offs and stale references — before a senior spends time on judgement.",
  },
];

export default async function Tools() {
  let status: ToolsStatus;
  let clients: ClientSummary[];
  try {
    [status, clients] = await Promise.all([
      api.get<ToolsStatus>("/tools/status"),
      api.get<ClientSummary[]>("/clients"),
    ]);
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) redirect("/login");
    throw err;
  }

  return (
    <Shell
      title="Tools"
      subtitle={
        status.ai_enabled
          ? `${status.provider === "ollama" ? "Local model" : "Claude"} · ${status.model}` +
            (status.ocr.available ? " · OCR ready" : " · OCR unavailable")
          : "No model available — see infra/.env"
      }
    >
      {!status.ai_enabled && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          No model is reachable
          {status.provider_detail?.reason
            ? ` (${status.provider_detail.reason})`
            : ""}
          . GST reconciliation still works — its matching is deterministic — but
          it won&apos;t write plain-English reasons for mismatches. The other
          three tools need a model.
        </div>
      )}

      {status.ai_enabled && status.provider === "ollama" && (
        <div className="rounded-xl border border-blue-300 bg-blue-50 px-4 py-3 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-200">
          Running on a local open-source model ({status.model}). Nothing leaves
          this machine, which matters for client financial data — but a small
          model makes more extraction and reasoning mistakes than Claude. The
          deterministic guards (balance check, reconciliation matching) catch the
          worst of it. Switch with <code>LLM_PROVIDER=anthropic</code> when
          accuracy matters more than privacy.
        </div>
      )}

      <section className="grid gap-4 sm:grid-cols-2">
        {TOOLS.map((tool) => {
          const state = status.tools[tool.key];
          return (
            <div
              key={tool.key}
              className="rounded-xl border border-black/10 bg-white p-5 dark:border-white/10 dark:bg-neutral-900"
            >
              <div className="mb-2 flex items-center justify-between gap-3">
                <h2 className="text-sm font-semibold tracking-tight">
                  {tool.name}
                </h2>
                <span
                  className={`rounded px-1.5 py-0.5 text-[11px] font-medium ${
                    state?.available
                      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
                      : "bg-neutral-100 text-neutral-600 dark:bg-neutral-800 dark:text-neutral-400"
                  }`}
                >
                  {state?.available ? "ready" : "no model"}
                </span>
              </div>
              <p className="text-sm leading-relaxed text-neutral-600 dark:text-neutral-400">
                {tool.blurb}
              </p>
            </div>
          );
        })}
      </section>

      <Card
        title="Documents → Excel register"
        hint="invoices in, purchase/sales register out"
      >
        <RegisterPanel
          clients={clients}
          enabled={!!status.tools.bank_parser?.available}
        />
      </Card>

      <Card
        title="GST reconciliation"
        hint="paste two JSON arrays — works with no model at all"
      >
        <ReconWorkbench clients={clients} />
      </Card>

      <Card
        title="Bank statement parser"
        hint={status.ocr.available ? "PDF, CSV, XLSX, or a scan/photo" : "PDF, CSV, XLSX"}
      >
        <BankUpload
          clients={clients}
          enabled={!!status.tools.bank_parser?.available}
          ocr={status.ocr.available}
        />
      </Card>

      <Card
        title="Knowledge assistant"
        hint="answers only from what's indexed below"
      >
        <AskPanel />
        <div className="mt-5 border-t border-black/10 pt-5 dark:border-white/15">
          <KnowledgePanel />
        </div>
      </Card>

      <Card
        title="Working-paper review"
        hint="first-pass mechanical check, not a substitute for review"
      >
        <WorkingPaperPanel enabled={!!status.tools.working_paper_review?.available} />
      </Card>
    </Shell>
  );
}
