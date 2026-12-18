import Link from "next/link";
import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { Funnel, ValueSplit } from "@/components/funnel";
import { Card, KeyValues, Loading, Mono, rise, Stat } from "@/components/ui";
import { api, runPath } from "@/lib/api";
import { count, percent, rupees, when } from "@/lib/format";
import type { RunOverview } from "@/lib/types";

function agentModel(agent: NonNullable<RunOverview["agent"]>): string {
  if (agent.provider === "none") return "none (every case went to review)";
  if (agent.provider === "down") return "simulated outage (--llm-down)";
  return `${agent.model} (${agent.provider})`;
}

async function Overview({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  let o: RunOverview;
  try {
    o = await api<RunOverview>(runPath(runId));
  } catch (error) {
    return apiFailure(error);
  }
  const acc = o.accuracy;
  const open = o.exceptions - o.reviewed;
  return (
    <div className="space-y-6">
      {/* The headline and the one thing to do next. */}
      <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
        <section {...rise(1)} className="rise rounded-2xl border border-line bg-surface p-6 sm:p-8">
          <div className="eyebrow text-muted">Match rate</div>
          <div className="mt-3 text-6xl leading-none font-medium tracking-[-0.05em] text-ink tabular-nums sm:text-7xl">
            {percent(o.match_rate_bps)}
          </div>
          <p className="mt-4 text-sm text-muted">
            {count(o.records_matched)} of {count(o.records)} records reconciled automatically
            {acc ? <>, with <span className="text-ink">{count(acc.wrong_matches)} wrong matches</span> against ground truth</> : null}.
          </p>
          <div className="mt-8 grid grid-cols-3 gap-6 border-t border-line pt-6">
            <Stat label="Precision" value={acc ? percent(acc.precision_bps) : "n/a"}
              sub={acc ? "of automatic matches" : "no ground truth"} />
            <Stat label="Throughput" value={o.records_per_second === null ? "n/a" : `${count(o.records_per_second)}/s`}
              sub={o.elapsed_ms === null ? "not measured" : `${count(o.elapsed_ms)} ms in all`} />
            <Stat label="Exceptions" value={count(o.exceptions)}
              sub={acc ? `${count(acc.exceptions_per_1000)} per 1,000 records` : undefined} />
          </div>
        </section>

        <section {...rise(2)}
          className="rise relative flex flex-col justify-between gap-6 overflow-hidden rounded-2xl border border-accent/30 bg-accent-soft p-6 sm:p-8">
          <div>
            <div className="eyebrow flex items-center gap-2 text-accent-ink">
              <span className="size-1.5 rounded-full bg-accent" aria-hidden />
              Needs a person
            </div>
            <div className="mt-3 text-4xl font-medium tracking-[-0.04em] text-ink tabular-nums sm:text-5xl">
              {rupees(o.value_at_risk)}
            </div>
            <p className="mt-3 text-sm text-muted">
              held in {count(o.exceptions)} exceptions.{" "}
              {open === 0 ? "Every one has been reviewed." : `${count(open)} still need a decision, most money first.`}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Link href={`/runs/${o.run_id}/exceptions`} className="pill pill-accent">
              {open === 0 ? "See the decisions" : "Start reviewing"} →
            </Link>
            <span className="text-xs text-muted">
              {count(o.reviewed)} of {count(o.exceptions)} reviewed
            </span>
          </div>
        </section>
      </div>

      <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
        <Card title="Where the matches came from" {...rise(3)}
          aside={<span className="eyebrow text-faint">records per stage</span>}>
          <Funnel steps={o.funnel} loops={o.loops} />
        </Card>
        <div className="space-y-4">
          <Card title="Money" {...rise(4)}>
            <ValueSplit reconciled={o.value_reconciled} atRisk={o.value_at_risk} format={rupees} />
            <p className="mt-4 text-xs text-muted">
              Reconciled counts ledger amounts (Loop A) and bank credits (Loop B) matched automatically. In exceptions
              is the amount at risk across the review queue.
            </p>
          </Card>
          <Card title="Agent" {...rise(5)}>
            {o.agent ? (
              <KeyValues rows={[
                ["Model", agentModel(o.agent)],
                ["Cases looked at", count(o.agent.clusters)],
                ["Auto-resolved", count(o.agent.auto_resolved)],
                ["Blocked by the gate", count(o.agent.gate_rejects)],
              ]} />
            ) : (
              <p className="text-sm text-muted">This run used the deterministic stages only.</p>
            )}
          </Card>
        </div>
      </div>

      {/* Reference detail, folded away until it's wanted. */}
      <details {...rise(6)} className="rise group rounded-2xl border border-line bg-surface">
        <summary className="flex cursor-pointer items-center justify-between gap-4 p-5 sm:px-6">
          <span className="eyebrow text-muted">Run details, accuracy and agent calls</span>
          <span className="pill px-3 group-open:pill-solid" aria-hidden>
            <span className="group-open:hidden">Show</span>
            <span className="hidden group-open:inline">Hide</span>
          </span>
        </summary>
        <div className="grid gap-8 border-t border-line p-5 sm:p-6 lg:grid-cols-3">
          <div>
            <h3 className="eyebrow mb-3 text-muted">Accuracy</h3>
            {acc && (
              <KeyValues rows={[
                ["Precision", percent(acc.precision_bps)],
                ["Recall", percent(acc.recall_bps)],
                ["Ceiling", `${percent(acc.ceiling_bps)} (records that belong to a true match)`],
                ["Exceptions", `${count(acc.exceptions_per_1000)} per 1,000 records`],
              ]} />
            )}
            <p className="mt-3 text-xs text-muted">{o.accuracy_note}</p>
          </div>
          <div>
            <h3 className="eyebrow mb-3 text-muted">Agent</h3>
            {o.agent ? (
              <KeyValues rows={[
                ["Model", agentModel(o.agent)],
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
          </div>
          <div>
            <h3 className="eyebrow mb-3 text-muted">Run</h3>
            <KeyValues rows={[
              ["Run id", <Mono key="id">{o.run_id}</Mono>],
              ["Dataset", o.label || "—"],
              ["Recorded", when(o.recorded_at)],
              ["Matcher", `v${o.matcher_version}, code ${o.code_version}`],
              ["Records", Object.entries(o.record_counts).map(([k, v]) => `${count(v)} ${k}`).join(", ")],
              ["Throughput", o.elapsed_ms === null ? "not measured" : `${count(o.records)} records in ${count(o.elapsed_ms)} ms`],
              ["Gate rejects", count(o.gate_rejects)],
              ["Ingest issues", o.ingest_issues.length === 0 ? "none" : `${count(o.ingest_issues.length)} rows not read`],
            ]} />
            {o.ingest_issues.length > 0 && (
              <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-muted">
                {o.ingest_issues.slice(0, 8).map((issue) => <li key={issue}>{issue}</li>)}
              </ul>
            )}
          </div>
        </div>
      </details>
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
