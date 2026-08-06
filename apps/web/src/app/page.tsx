import { redirect } from "next/navigation";
import { api, ApiError, type Dashboard } from "@/lib/api";
import { Card, Shell, Stat } from "@/components/shell";
import { FilingTable } from "@/components/filing-table";
import { GenerateButton } from "@/components/generate-button";

export const dynamic = "force-dynamic";

export default async function Today() {
  let data: Dashboard;
  try {
    data = await api.get<Dashboard>("/dashboard");
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) redirect("/login");
    throw err;
  }

  const { counts } = data;
  const dueSoon = data.upcoming.filter((f) => (f.days_to_due ?? 0) <= 7);

  return (
    <Shell
      title="Today"
      subtitle={`${counts.active_clients} active client${counts.active_clients === 1 ? "" : "s"}`}
      action={<GenerateButton />}
    >
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat
          label="Overdue"
          value={counts.overdue}
          tone={counts.overdue > 0 ? "danger" : "normal"}
        />
        <Stat
          label="Due this week"
          value={counts.due_this_week}
          tone={counts.due_this_week > 0 ? "warn" : "normal"}
        />
        <Stat label="Due in 30 days" value={counts.due_this_month} />
        <Stat
          label="Statements to review"
          value={counts.unreviewed_statements}
          tone={counts.unreviewed_statements > 0 ? "warn" : "normal"}
        />
      </section>

      {counts.overdue > 0 && (
        <Card title="Overdue" hint="oldest first">
          <FilingTable filings={data.overdue} />
        </Card>
      )}

      <Card title="Next 7 days">
        <FilingTable
          filings={dueSoon}
          empty="Nothing due in the next week."
        />
      </Card>

      <Card title="After that" hint="next 50 filings">
        <FilingTable
          filings={data.upcoming.filter((f) => (f.days_to_due ?? 0) > 7)}
          empty="No upcoming filings. Generate the calendar to populate this."
        />
      </Card>
    </Shell>
  );
}
