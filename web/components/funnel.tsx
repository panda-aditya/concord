import { count, STAGE_LABEL } from "@/lib/format";
import type { FunnelStep, LoopOverview } from "@/lib/types";

const LOOP_NAME = { A: "Loop A · ledger ↔ Razorpay", B: "Loop B · settlements ↔ bank" } as const;

/** Records each stage reconciled, per loop. The stages share one neutral colour and what's left for a
 * person is orange, the dashboard's colour for "needs a person"; every bar carries its name and value,
 * so the rows double as the table view and nothing rests on colour alone. */
export function Funnel({ steps, loops }: { steps: FunnelStep[]; loops: LoopOverview[] }) {
  return (
    <div className="space-y-7">
      {loops.map((loop) => {
        const rows = steps.filter((s) => s.loop === loop.loop);
        const left = loop.records - loop.records_matched;
        return (
          <figure key={loop.loop}>
            <figcaption className="mb-3 flex items-baseline justify-between gap-3 text-sm">
              <span className="text-ink">{LOOP_NAME[loop.loop]}</span>
              <span className="eyebrow text-faint">{count(loop.records)} records</span>
            </figcaption>
            <div className="space-y-2">
              {rows.map((s) => (
                <Bar key={s.stage} name={STAGE_LABEL[s.stage] ?? s.stage} value={s.records} total={loop.records}
                  tip={`${count(s.records)} records in ${count(s.matches)} matches`} />
              ))}
              <Bar name="Left for review" value={left} total={loop.records} accent
                tip={`${count(left)} records not auto-matched`} />
            </div>
          </figure>
        );
      })}
    </div>
  );
}

function Bar({ name, value, total, tip, accent = false }: {
  name: string; value: number; total: number; tip: string; accent?: boolean;
}) {
  const width = total === 0 ? 0 : (value / total) * 100; // display geometry only
  return (
    <div className="group grid grid-cols-[8.5rem_1fr_4rem] items-center gap-3 text-sm">
      <span className={accent ? "text-accent-ink" : "text-muted"}>{name}</span>
      <div className="relative h-2.5 rounded-full bg-track">
        <div
          className={`h-full rounded-full ${accent ? "bg-accent" : "bg-series-1"} transition-opacity group-hover:opacity-75`}
          style={{ width: `${width}%`, minWidth: value > 0 ? 4 : 0 }}
        />
        <span role="tooltip"
          className="pointer-events-none absolute -top-9 left-0 z-10 hidden rounded-full bg-ink px-3 py-1 text-xs whitespace-nowrap text-page group-hover:block">
          {tip}
        </span>
      </div>
      <span className="text-right tabular-nums text-ink">{count(value)}</span>
    </div>
  );
}

/** ₹ reconciled automatically against ₹ left in exceptions: a two-part bar with a key and direct
 * values, so identity never rests on colour alone. */
export function ValueSplit({ reconciled, atRisk, format }: {
  reconciled: number; atRisk: number; format: (paise: number) => string;
}) {
  const total = reconciled + atRisk;
  const share = total === 0 ? 0 : (reconciled / total) * 100; // display geometry only
  return (
    <div>
      <div className="flex h-2.5 gap-0.5 overflow-hidden rounded-full">
        <div className="rounded-l-full bg-series-1" style={{ width: `${share}%` }} title={`Reconciled: ${format(reconciled)}`} />
        <div className="flex-1 rounded-r-full bg-accent" title={`In exceptions: ${format(atRisk)}`} />
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-4">
        <div>
          <dt className="eyebrow flex items-center gap-2 text-muted">
            <span className="size-2 rounded-full bg-series-1" aria-hidden /> Reconciled
          </dt>
          <dd className="mt-1 text-lg font-medium tabular-nums text-ink">{format(reconciled)}</dd>
        </div>
        <div>
          <dt className="eyebrow flex items-center gap-2 text-muted">
            <span className="size-2 rounded-full bg-accent" aria-hidden /> In exceptions
          </dt>
          <dd className="mt-1 text-lg font-medium tabular-nums text-ink">{format(atRisk)}</dd>
        </div>
      </dl>
    </div>
  );
}
