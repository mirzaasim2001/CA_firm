import Link from "next/link";
import { redirect } from "next/navigation";
import { api, ApiError, ENTITY_LABEL, type ClientSummary } from "@/lib/api";
import { Card, Empty, Shell } from "@/components/shell";
import { NewClientForm } from "@/components/new-client-form";

export const dynamic = "force-dynamic";

export default async function Clients() {
  let clients: ClientSummary[];
  try {
    clients = await api.get<ClientSummary[]>("/clients");
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) redirect("/login");
    throw err;
  }

  return (
    <Shell
      title="Clients"
      subtitle="Compliance profile drives what the calendar generates"
    >
      <Card title="Add a client">
        <NewClientForm />
      </Card>

      <Card title={`${clients.length} client${clients.length === 1 ? "" : "s"}`}>
        {clients.length === 0 ? (
          <Empty>No clients yet. Add one above.</Empty>
        ) : (
          <div className="-mx-2 overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead>
                <tr className="text-left text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                  <th className="px-2 py-2 font-medium">Name</th>
                  <th className="px-2 py-2 font-medium">Type</th>
                  <th className="px-2 py-2 font-medium">GST</th>
                  <th className="px-2 py-2 font-medium text-right">Overdue</th>
                  <th className="px-2 py-2 font-medium text-right">Due 14d</th>
                  <th className="px-2 py-2 font-medium">Next</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-black/5 dark:divide-white/10">
                {clients.map((c) => (
                  <tr key={c.id}>
                    <td className="px-2 py-2.5 font-medium">
                      <Link
                        href={`/calendar?client=${c.id}`}
                        className="hover:underline"
                      >
                        {c.name}
                      </Link>
                    </td>
                    <td className="px-2 py-2.5 text-neutral-500 dark:text-neutral-400">
                      {ENTITY_LABEL[c.entity] ?? c.entity}
                    </td>
                    <td className="px-2 py-2.5 text-neutral-500 dark:text-neutral-400">
                      {c.gst_registered
                        ? c.gst_scheme.replace("_", " ")
                        : "—"}
                    </td>
                    <td className="px-2 py-2.5 text-right tabular-nums">
                      {c.overdue > 0 ? (
                        <span className="font-medium text-red-600 dark:text-red-400">
                          {c.overdue}
                        </span>
                      ) : (
                        <span className="text-neutral-400">0</span>
                      )}
                    </td>
                    <td className="px-2 py-2.5 text-right tabular-nums">
                      {c.due_soon || <span className="text-neutral-400">0</span>}
                    </td>
                    <td className="px-2 py-2.5 text-neutral-500 dark:text-neutral-400">
                      {c.next_due_date
                        ? `${c.next_due_label ?? ""} · ${c.next_due_date}`
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </Shell>
  );
}
