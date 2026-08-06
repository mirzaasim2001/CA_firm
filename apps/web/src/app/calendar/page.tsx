import Link from "next/link";
import { redirect } from "next/navigation";
import {
  api,
  ApiError,
  CATEGORY_LABEL,
  type Category,
  type ClientSummary,
  type Filing,
} from "@/lib/api";
import { Card, Shell } from "@/components/shell";
import { FilingTable } from "@/components/filing-table";

export const dynamic = "force-dynamic";

const CATEGORIES: Category[] = ["gst", "tds", "income_tax", "roc", "payroll"];

export default async function Calendar({
  searchParams,
}: {
  searchParams: Promise<{ client?: string; category?: string; status?: string }>;
}) {
  const params = await searchParams;

  const query = new URLSearchParams({ limit: "500" });
  if (params.client) query.set("client_id", params.client);
  if (params.category) query.set("category", params.category);
  query.set("status", params.status ?? "pending");

  let filings: Filing[];
  let clients: ClientSummary[];
  try {
    [filings, clients] = await Promise.all([
      api.get<Filing[]>(`/filings?${query}`),
      api.get<ClientSummary[]>("/clients"),
    ]);
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) redirect("/login");
    throw err;
  }

  const selected = clients.find((c) => c.id === params.client);
  const byMonth = groupByMonth(filings);

  return (
    <Shell
      title="Calendar"
      subtitle={
        selected
          ? `${selected.name} — ${filings.length} open filings`
          : `${filings.length} open filings across all clients`
      }
    >
      <Card>
        <div className="space-y-3">
          <Filters
            label="Client"
            current={params.client}
            base={params}
            param="client"
            options={clients.map((c) => [c.id, c.name])}
          />
          <Filters
            label="Category"
            current={params.category}
            base={params}
            param="category"
            options={CATEGORIES.map((c) => [c, CATEGORY_LABEL[c]])}
          />
        </div>
      </Card>

      {byMonth.length === 0 ? (
        <Card>
          <p className="py-3 text-sm text-neutral-500 dark:text-neutral-400">
            Nothing matches. Try clearing the filters, or press{" "}
            <Link href="/" className="underline">
              Refresh calendar
            </Link>{" "}
            on Today if you haven&apos;t generated filings yet.
          </p>
        </Card>
      ) : (
        byMonth.map(([month, rows]) => (
          <Card key={month} title={month} hint={`${rows.length} filings`}>
            <FilingTable filings={rows} showClient={!params.client} />
          </Card>
        ))
      )}
    </Shell>
  );
}

function Filters({
  label,
  param,
  current,
  base,
  options,
}: {
  label: string;
  param: string;
  current?: string;
  base: Record<string, string | undefined>;
  options: [string, string][];
}) {
  const href = (value?: string) => {
    const next = new URLSearchParams();
    for (const [k, v] of Object.entries(base)) if (v) next.set(k, v);
    if (value) next.set(param, value);
    else next.delete(param);
    return `/calendar?${next}`;
  };

  const pill = (active: boolean) =>
    `rounded-full px-2.5 py-1 text-xs transition-colors ${
      active
        ? "bg-neutral-900 text-white dark:bg-white dark:text-neutral-900"
        : "border border-black/15 hover:bg-black/5 dark:border-white/20 dark:hover:bg-white/10"
    }`;

  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="w-16 shrink-0 text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
        {label}
      </span>
      <Link href={href(undefined)} className={pill(!current)}>
        All
      </Link>
      {options.map(([value, text]) => (
        <Link key={value} href={href(value)} className={pill(current === value)}>
          {text}
        </Link>
      ))}
    </div>
  );
}

function groupByMonth(filings: Filing[]): [string, Filing[]][] {
  const groups = new Map<string, Filing[]>();
  for (const f of filings) {
    const [y, m] = f.due_date.split("-").map(Number);
    const key = new Date(y, m - 1, 1).toLocaleDateString("en-IN", {
      month: "long",
      year: "numeric",
    });
    const list = groups.get(key);
    if (list) list.push(f);
    else groups.set(key, [f]);
  }
  // Insertion order follows due_date because the API returns them sorted.
  return [...groups.entries()];
}
