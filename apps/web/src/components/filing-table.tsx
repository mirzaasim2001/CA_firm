import Link from "next/link";
import type { Filing } from "@/lib/api";
import { Empty, Tag } from "./shell";
import { MarkFiledButton } from "./mark-filed-button";

/** Shared row list for the dashboard and the calendar. */
export function FilingTable({
  filings,
  empty = "Nothing here.",
  showClient = true,
}: {
  filings: Filing[];
  empty?: string;
  showClient?: boolean;
}) {
  if (filings.length === 0) return <Empty>{empty}</Empty>;

  return (
    <div className="-mx-2 overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
            <th className="px-2 py-2 font-medium">Due</th>
            {showClient && <th className="px-2 py-2 font-medium">Client</th>}
            <th className="px-2 py-2 font-medium">Filing</th>
            <th className="px-2 py-2 font-medium">Period</th>
            <th className="px-2 py-2 font-medium" />
          </tr>
        </thead>
        <tbody className="divide-y divide-black/5 dark:divide-white/10">
          {filings.map((f) => (
            <tr key={f.id}>
              <td className="whitespace-nowrap px-2 py-2.5">
                <span
                  className={
                    f.overdue
                      ? "font-medium text-red-600 dark:text-red-400"
                      : ""
                  }
                >
                  {formatDate(f.due_date)}
                </span>
                <span className="ml-2 text-xs text-neutral-500 dark:text-neutral-400">
                  {relativeDays(f.days_to_due)}
                </span>
                {f.due_date !== f.statutory_due_date && (
                  <span
                    title={`Statutory date ${formatDate(f.statutory_due_date)}`}
                    className="ml-1 text-xs text-amber-600 dark:text-amber-400"
                  >
                    ·extended
                  </span>
                )}
              </td>
              {showClient && (
                <td className="px-2 py-2.5">
                  <Link
                    href={`/calendar?client=${f.client_id}`}
                    className="hover:underline"
                  >
                    {f.client_name}
                  </Link>
                </td>
              )}
              <td className="px-2 py-2.5">
                <div className="flex items-center gap-2">
                  <Tag category={f.category} />
                  <span>{f.form ?? f.obligation_code}</span>
                </div>
              </td>
              <td className="whitespace-nowrap px-2 py-2.5 text-neutral-500 dark:text-neutral-400">
                {f.period_label}
              </td>
              <td className="px-2 py-2.5 text-right">
                <MarkFiledButton id={f.id} status={f.status} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function formatDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "2-digit",
  });
}

function relativeDays(days: number | null): string {
  if (days === null) return "";
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days > 0) return `in ${days}d`;
  return `${Math.abs(days)}d late`;
}
