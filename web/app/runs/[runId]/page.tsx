import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { Funnel, ValueSplit } from "@/components/funnel";
import { Card, KeyValues, Loading, Mono, Stat, TextLink } from "@/components/ui";
import { api, runPath } from "@/lib/api";
import { count, percent, rupees, when } from "@/lib/format";
import type { RunOverview } from "@/lib/types";

async function Overview({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  let o: RunOverview;
  try {
    o = await api<RunOverview>(runPath(runId));
  } catch (error) {
    return apiFailure(error);
  }
  const acc = o.accuracy;
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <Stat label="Match rate" value={percent(o.match_rate_bps)}
          sub={`${count(o.records_matched)} of ${count(o.records)} records`} />
        <Stat label="Precision" value={acc ? percent(acc.precision_bps) : "n/a"}
          sub={acc ? `${count(acc.wrong_matches)} wrong matches` : "no ground truth"} />
        <Stat label="Reconciled" value={rupees(o.value_reconciled)} sub={`${count(o.accepted)} matches`} />
        <Stat label="In exceptions" value={rupees(o.value_at_risk)}
          sub={`${count(o.exceptions)} exceptions, ${count(o.reviewed)} reviewed`} />
        <Stat label="Throughput" value={o.records_per_second === null ? "n/a" : `${count(o.records_per_second)}/s`}
          sub={o.elapsed_ms === null ? "not measured" : `${count(o.records)} records in ${count(o.elapsed_ms)} ms`} />
      </div>

      <div className="grid gap-6 lg:grid-cols-[3fr_2fr]">
        <Card title="Stage-by-stage funnel" aside={<span className="text-xs text-muted">records reconciled per stage</span>}>
          <Funnel steps={o.funnel} loops={o.loops} />
        </Card>
        <div className="space-y-6">
          <Card title="Money">
            <ValueSplit reconciled={o.value_reconciled} atRisk={o.value_at_risk} format={rupees} />
            <p className="mt-4 text-xs text-muted">
              Reconciled counts ledger amounts (Loop A) and bank credits (Loop B) matched automatically.
              In exceptions is the amount at risk across the{" "}
              <TextLink href={`/runs/${o.run_id}/exceptions`}>exception queue</TextLink>.
            </p>
          </Card>
          <Card title="Accuracy">
            {acc ? (
              <KeyValues rows={[
                ["Precision", percent(acc.precision_bps)],
                ["Recall", percent(acc.recall_bps)],
                ["Ceiling", `${percent(acc.ceiling_bps)} (records that belong to a true match)`],
                ["Exceptions", `${count(acc.exceptions_per_1000)} per 1,000 records`],
              ]} />
            ) : null}
            <p className={`text-xs text-muted ${acc ? "mt-3" : ""}`}>{o.accuracy_note}</p>
          </Card>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Agent">
          {o.agent ? (
            <KeyValues rows={[
              ["Model", o.agent.provider === "none" ? "none (every case went to review)"
                : o.agent.provider === "down" ? "simulated outage (--llm-down)"
                : `${o.agent.model} (${o.agent.provider})`],
              ["Cases looked at", count(o.agent.clusters)],
              ["Sent to the model", count(o.agent.asked_model)],
              ["Auto-resolved", count(o.agent.auto_resolved)],
              ["Blocked by the gate", count(o.agent.gate_rejects)],
              ["Model calls failed", o.agent.model_errors === 0 ? "none"
                : `${count(o.agent.model_errors)}: the model was unavailable, so those cases went to review`],
            ]} />
          ) : (
            <p className="text-sm text-muted">This run used the deterministic stages only.</p>
          )}
        </Card>
        <Card title="Run">
          <KeyValues rows={[
            ["Run id", <Mono key="id">{o.run_id}</Mono>],
            ["Dataset", o.label || "—"],
            ["Recorded", when(o.recorded_at)],
            ["Matcher", `v${o.matcher_version}, code ${o.code_version}`],
            ["Records", Object.entries(o.record_counts).map(([k, v]) => `${count(v)} ${k}`).join(", ")],
            ["Gate rejects", count(o.gate_rejects)],
            ["Ingest issues", o.ingest_issues.length === 0 ? "none" : `${count(o.ingest_issues.length)} rows not read`],
          ]} />
          {o.ingest_issues.length > 0 && (
            <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-muted">
              {o.ingest_issues.slice(0, 8).map((issue) => <li key={issue}>{issue}</li>)}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

export default function OverviewPage({ params }: PageProps<"/runs/[runId]">) {
  return (
    <Suspense fallback={<Loading what="the run" />}>
      <Overview params={params} />
    </Suspense>
  );
}
