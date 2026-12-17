import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { Card, Loading, Mono, Notice, TextLink } from "@/components/ui";
import { api } from "@/lib/api";
import { count, when } from "@/lib/format";
import type { RunSummary } from "@/lib/types";

async function Runs() {
  let runs: RunSummary[];
  try {
    runs = await api<RunSummary[]>("/runs");
  } catch (error) {
    return apiFailure(error);
  }
  if (runs.length === 0) {
    return (
      <Notice title="No runs recorded yet">
        Record one with <Mono>concord match &lt;dataset&gt; --db &lt;store&gt;</Mono>, then reload.
      </Notice>
    );
  }
  return (
    <Card title="Recorded runs">
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-muted">
          <tr>
            <th className="pb-2 font-medium">Run</th>
            <th className="pb-2 font-medium">Dataset</th>
            <th className="pb-2 font-medium">Recorded</th>
            <th className="pb-2 text-right font-medium">Records</th>
            <th className="pb-2 text-right font-medium">Matches</th>
            <th className="pb-2 text-right font-medium">Exceptions</th>
            <th className="pb-2 text-right font-medium">Reviewed</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {runs.map((r) => (
            <tr key={r.run_id}>
              <td className="py-2">
                <TextLink href={`/runs/${r.run_id}`}>
                  <Mono>{r.run_id}</Mono>
                </TextLink>
              </td>
              <td className="py-2">{r.label || "—"}</td>
              <td className="py-2 text-muted">{when(r.recorded_at)}</td>
              <td className="py-2 text-right tabular-nums">{count(r.records)}</td>
              <td className="py-2 text-right tabular-nums">{count(r.accepted)}</td>
              <td className="py-2 text-right tabular-nums">{count(r.exceptions)}</td>
              <td className="py-2 text-right tabular-nums">
                {count(r.reviewed)} / {count(r.exceptions)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

export default function Home() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Runs</h1>
        <p className="mt-1 text-sm text-muted">
          Each run reconciles a ledger, Razorpay&apos;s settlement report and a bank statement.
        </p>
      </div>
      <Suspense fallback={<Loading what="runs" />}>
        <Runs />
      </Suspense>
    </div>
  );
}
