import { count, STAGE_LABEL } from "@/lib/format";
import type { FunnelStep, LoopOverview } from "@/lib/types";

const LOOP_NAME = { A: "Loop A · ledger ↔ Razorpay", B: "Loop B · settlements ↔ bank" } as const;

/** Records each stage reconciled, per loop: one series, so one colour and no legend; every bar is
 * labelled with its value and the rows double as the table view. */
export function Funnel({ steps, loops }: { steps: FunnelStep[]; loops: LoopOverview[] }) {
  return (
    <div className="space-y-6">
      {loops.map((loop) => {
        const rows = steps.filter((s) => s.loop === loop.loop);
        const left = loop.records - loop.records_matched;
        return (
          <figure key={loop.loop}>
            <figcaption className="mb-2 text-xs font-medium text-muted">
              {LOOP_NAME[loop.loop]} · {count(loop.records)} records
            </figcaption>
            <div className="space-y-1.5">
              {rows.map((s) => (
                <Bar key={s.stage} name={STAGE_LABEL[s.stage] ?? s.stage} value={s.records} total={loop.records}
                  tip={`${count(s.records)} records in ${count(s.matches)} matches`} />
              ))}
              <Bar name="Left for review" value={left} total={loop.records} muted
                tip={`${count(left)} records not auto-matched`} />
            </div>
          </figure>
        );
      })}
    </div>
  );
}

function Bar({ name, value, total, tip, muted = false }: {
  name: string; value: number; total: number; tip: string; muted?: boolean;
}) {
  const width = total === 0 ? 0 : (value / total) * 100; // display geometry only
  return (
    <div className="group grid grid-cols-[9rem_1fr_4.5rem] items-center gap-3 text-sm" title={tip}>
      <span className="text-muted">{name}</span>
      <div className="relative h-3 rounded-r bg-track">
        <div
          className={`h-3 rounded-r ${muted ? "bg-muted/50" : "bg-series-1"} transition-opacity group-hover:opacity-80`}
          style={{ width: `${width}%`, minWidth: value > 0 ? "2px" : 0 }}
        />
        <span role="tooltip"
          className="pointer-events-none absolute -top-8 left-0 z-10 hidden rounded-md bg-ink px-2 py-1 text-xs whitespace-nowrap text-surface group-hover:block">
          {tip}
        </span>
      </div>
      <span className="text-right tabular-nums text-ink">{count(value)}</span>
    </div>
  );
}

/** ₹ reconciled automatically against ₹ left in exceptions: a two-part bar with a legend and
 * direct labels, so identity never rests on colour alone. */
export function ValueSplit({ reconciled, atRisk, format }: {
  reconciled: number; atRisk: number; format: (paise: number) => string;
}) {
  const total = reconciled + atRisk;
  const share = total === 0 ? 0 : (reconciled / total) * 100;
  return (
    <div>
      <div className="flex h-3 gap-0.5 overflow-hidden rounded">
        <div className="bg-series-1" style={{ width: `${share}%` }} title={`Reconciled: ${format(reconciled)}`} />
        <div className="flex-1 bg-series-2" title={`In exceptions: ${format(atRisk)}`} />
      </div>
      <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
        <span className="flex items-center gap-2">
          <span className="size-2.5 rounded-sm bg-series-1" aria-hidden />
          <span className="text-muted">Reconciled</span>
          <span className="tabular-nums text-ink">{format(reconciled)}</span>
        </span>
        <span className="flex items-center gap-2">
          <span className="size-2.5 rounded-sm bg-series-2" aria-hidden />
          <span className="text-muted">In exceptions</span>
          <span className="tabular-nums text-ink">{format(atRisk)}</span>
        </span>
      </div>
    </div>
  );
}
