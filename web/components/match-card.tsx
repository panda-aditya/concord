import { Badge, KeyValues, Mono, TextLink } from "@/components/ui";
import { KIND_LABEL, percent, rupees, STAGE_LABEL } from "@/lib/format";
import type { Json, MatchView } from "@/lib/types";

function show(value: Json, key: string): string {
  if (typeof value === "number" && /amount|total|shortfall|gap|delta|fee|tax|credit|debit/.test(key)) {
    return rupees(value);
  }
  if (value === null) return "—";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** A match with the rule that fired, its evidence and the arithmetic that balances it. */
export function MatchCard({ match, runId, focus }: { match: MatchView; runId: string; focus?: string }) {
  const a = match.arithmetic;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="info">Loop {match.loop}</Badge>
        <Badge>{STAGE_LABEL[match.stage] ?? match.stage}</Badge>
        <span className="text-sm text-ink">
          rule <Mono>{match.rule}</Mono>
        </span>
        <span className="ml-auto text-sm text-muted">confidence {percent(match.confidence_bps)}</span>
      </div>

      <div>
        <h3 className="eyebrow mb-2 text-muted">Records</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <tbody>
              {match.members.map((m) => (
                <tr key={`${m.kind}:${m.id}`} className={`border-t border-line ${m.id === focus ? "bg-accent-soft" : ""}`}>
                  <td className="py-2 pr-3 pl-2 whitespace-nowrap text-muted">{KIND_LABEL[m.kind]}</td>
                  <td className="py-2 pr-3">
                    <TextLink href={`/runs/${runId}/explorer?kind=${m.kind}&id=${encodeURIComponent(m.id)}`}>
                      <Mono>{m.id}</Mono>
                    </TextLink>
                  </td>
                  <td className="py-2 pr-3 text-muted">{m.label}</td>
                  <td className="py-2 pr-2 text-right whitespace-nowrap tabular-nums">{rupees(m.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div>
        <h3 className="eyebrow mb-2 text-muted">Arithmetic</h3>
        <table className="w-full text-sm">
          <tbody>
            {a.lines.map((l) => (
              <tr key={l.label} className="border-t border-line">
                <td className="py-2 text-muted">{l.label}</td>
                <td className="py-2 text-right tabular-nums">{rupees(l.amount)}</td>
              </tr>
            ))}
            <tr className="border-t border-line">
              <td className="py-2 text-muted">Difference ({a.lines[0]?.label.toLowerCase()} − {a.lines[1]?.label.toLowerCase()})</td>
              <td className="py-2 text-right tabular-nums">{rupees(a.difference)}</td>
            </tr>
            {a.journal_total !== 0 && (
              <tr className="border-t border-line">
                <td className="py-2 text-muted">Covered by proposed journal entries (effect on the control account)</td>
                <td className="py-2 text-right tabular-nums">{rupees(a.journal_total)}</td>
              </tr>
            )}
            <tr className="border-t border-line-strong font-medium">
              <td className="py-2">Unexplained</td>
              <td className={`py-2 text-right tabular-nums ${a.unexplained === 0 ? "text-good" : "text-bad"}`}>
                {a.unexplained === 0 ? "✓ " : ""}{rupees(a.unexplained)}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      {match.journal_entries.length > 0 && (
        <div>
          <h3 className="eyebrow mb-2 text-muted">Proposed journal entries · never posted</h3>
          <ul className="space-y-1.5 text-sm">
            {match.journal_entries.map((j, i) => (
              <li key={i} className="rounded-lg bg-track px-3 py-2">
                <Mono>Dr {String(j.debit_account)} / Cr {String(j.credit_account)}</Mono>{" "}
                <span className="tabular-nums">{typeof j.amount === "number" ? rupees(j.amount) : ""}</span>
                {j.memo ? <span className="text-muted"> · {String(j.memo)}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      )}

      {Object.keys(match.evidence).length > 0 && (
        <div>
          <h3 className="eyebrow mb-2 text-muted">Evidence</h3>
          <KeyValues rows={Object.entries(match.evidence).map(([k, v]) => [k, <Mono key={k}>{show(v, k)}</Mono>])} />
        </div>
      )}
    </div>
  );
}
