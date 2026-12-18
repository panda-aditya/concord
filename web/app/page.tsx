import Link from "next/link";
import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { Eyebrow, Loading, Meter, Mono, Notice, rise } from "@/components/ui";
import { api } from "@/lib/api";
import { count, label, when } from "@/lib/format";
import type { RunSummary } from "@/lib/types";

function RunCard({ r, step }: { r: RunSummary; step: number }) {
  const left = r.exceptions - r.reviewed;
  const { className, style } = rise(step);
  return (
    <Link href={`/runs/${r.run_id}`} style={style}
      className={`${className} group relative flex flex-col justify-between gap-8 rounded-2xl border border-line bg-surface p-6 transition-colors hover:border-line-strong hover:bg-raised`}>
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="text-2xl font-medium tracking-[-0.03em] text-ink">
            {r.label ? label(r.label) : "Untitled run"}
            <span className="text-accent">.</span>
          </div>
          <div className="mt-1 truncate text-xs text-muted">
            <Mono>{r.run_id}</Mono> · {when(r.recorded_at)}
          </div>
        </div>
        <span className="pill shrink-0 px-3 transition-colors group-hover:pill-solid" aria-hidden>Open →</span>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div>
          <div className="eyebrow text-muted">Records</div>
          <div className="mt-1 text-xl font-medium tabular-nums">{count(r.records)}</div>
        </div>
        <div>
          <div className="eyebrow text-muted">Matches</div>
          <div className="mt-1 text-xl font-medium tabular-nums">{count(r.accepted)}</div>
        </div>
        <div>
          <div className="eyebrow text-muted">To review</div>
          <div className={`mt-1 text-xl font-medium tabular-nums ${left > 0 ? "text-accent-ink" : "text-good"}`}>
            {count(left)}
          </div>
        </div>
      </div>

      <Meter value={r.reviewed} max={r.exceptions} tone={left === 0 ? "good" : "accent"}
        label={r.exceptions === 0 ? "No exceptions: everything reconciled automatically"
          : `${count(r.reviewed)} of ${count(r.exceptions)} exceptions reviewed`} />
    </Link>
  );
}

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
    <div className="grid gap-4 md:grid-cols-2">
      {runs.map((r, i) => <RunCard key={r.run_id} r={r} step={i + 2} />)}
    </div>
  );
}

export default function Home() {
  return (
    <div className="space-y-10">
      <div {...rise(0)} className="rise max-w-3xl">
        <Eyebrow index="01" rule>Runs</Eyebrow>
        <h1 className="mt-5 text-4xl leading-[1.02] font-medium tracking-[-0.045em] text-ink sm:text-6xl">
          Money that has to add up<span className="text-accent">.</span>
        </h1>
        <p className="mt-5 max-w-xl text-base text-muted sm:text-lg">
          Each run reconciles a ledger, Razorpay&apos;s settlement report and a bank statement. Matches come with
          their evidence; what&apos;s left waits here for a person.
        </p>
      </div>
      <Suspense fallback={<Loading what="runs" />}>
        <Runs />
      </Suspense>
    </div>
  );
}
