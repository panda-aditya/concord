import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { MatchCard } from "@/components/match-card";
import { Badge, Card, KeyValues, Loading, Mono, Notice, TextLink } from "@/components/ui";
import { api, ApiError, runPath } from "@/lib/api";
import { KIND_LABEL, label, rupees } from "@/lib/format";
import type { Json, RecordDetail, RecordView } from "@/lib/types";

const KINDS = ["ledger", "razorpay_txn", "settlement", "bank_credit"];

function one(value: string | string[] | undefined): string {
  return (Array.isArray(value) ? value[0] : value) ?? "";
}

function show(value: Json, key: string): string {
  if (value === null) return "—";
  if (typeof value === "number" && /amount|credit|debit|fee|tax|due/.test(key)) return rupees(value);
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

async function Results({ runId, q, kind, id }: { runId: string; q: string; kind: string; id: string }) {
  let rows: RecordView[];
  try {
    rows = await api<RecordView[]>(runPath(runId, `/records?q=${encodeURIComponent(q)}&limit=60`));
  } catch (error) {
    return apiFailure(error);
  }
  if (rows.length === 0) return <p className="text-sm text-muted">No records match “{q}”.</p>;
  return (
    <ul className="divide-y divide-line text-sm">
      {rows.map((r) => {
        const selected = r.kind === kind && r.id === id;
        return (
          <li key={`${r.kind}:${r.id}`} className={selected ? "bg-info-bg" : undefined}>
            <a href={`?q=${encodeURIComponent(q)}&kind=${r.kind}&id=${encodeURIComponent(r.id)}`}
              className="flex items-center justify-between gap-3 px-2 py-2 hover:bg-chip">
              <span className="min-w-0">
                <span className="block text-xs text-muted">{KIND_LABEL[r.kind]}</span>
                <Mono>{r.id}</Mono>
              </span>
              <span className="flex shrink-0 items-center gap-2">
                <span className="tabular-nums">{rupees(r.amount)}</span>
                {r.match_id ? <Badge tone="good">matched</Badge> : r.exception_ids.length > 0 ? <Badge tone="warn">exception</Badge> : <Badge>—</Badge>}
              </span>
            </a>
          </li>
        );
      })}
    </ul>
  );
}

async function Detail({ runId, kind, id }: { runId: string; kind: string; id: string }) {
  if (!KINDS.includes(kind)) return <Notice title="Unknown record kind">Pick a record from the list.</Notice>;
  let d: RecordDetail;
  try {
    d = await api<RecordDetail>(runPath(runId, `/record?kind=${kind}&id=${encodeURIComponent(id)}`));
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) {
      return <Notice title="No such record">{error.message}</Notice>;
    }
    return apiFailure(error);
  }
  const r = d.record;
  return (
    <div className="space-y-6">
      <Card title={`${KIND_LABEL[r.kind]} ${r.id}`} aside={<span className="tabular-nums text-sm">{rupees(r.amount)}</span>}>
        <KeyValues rows={Object.entries(r.details).map(([k, v]) => [label(k), show(v, k)])} />
      </Card>
      <Card title="Match">
        {d.match ? (
          <MatchCard match={d.match} runId={runId} focus={r.id} />
        ) : (
          <p className="text-sm text-muted">Not matched automatically{d.exceptions.length > 0 ? "; see the exception below." : "."}</p>
        )}
      </Card>
      {d.exceptions.map((x) => (
        <Card key={x.id} title={`Exception: ${label(x.category)}`} aside={<span className="tabular-nums text-sm">{rupees(x.amount_at_risk)} at risk</span>}>
          <p className="text-sm">{x.diagnosis}</p>
          <p className="mt-2 text-xs text-muted">
            <Mono>{x.id}</Mono> · {label(x.status)} ·{" "}
            <TextLink href={`/runs/${runId}/exceptions`}>review in the queue</TextLink>
          </p>
        </Card>
      ))}
    </div>
  );
}

async function Explorer({ params, searchParams }: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [{ runId }, sp] = await Promise.all([params, searchParams]);
  const q = one(sp.q).slice(0, 100);
  const kind = one(sp.kind);
  const id = one(sp.id);
  return (
    <div className="grid gap-6 lg:grid-cols-[22rem_1fr]">
      <Card title="Find a record">
        <form className="mb-3 flex gap-2">
          <input name="q" defaultValue={q} placeholder="Id, receipt, UTR or narration" aria-label="Search records"
            className="min-w-0 flex-1 rounded-md border border-line bg-page px-2 py-1.5 text-sm" />
          <button className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-surface">Search</button>
        </form>
        {!q && <p className="mb-2 text-xs text-muted">Records in exceptions first.</p>}
        <Suspense fallback={<Loading what="records" />}>
          <Results runId={runId} q={q} kind={kind} id={id} />
        </Suspense>
      </Card>
      <div>
        {kind && id ? (
          <Suspense fallback={<Loading what="the record" />}>
            <Detail runId={runId} kind={kind} id={id} />
          </Suspense>
        ) : (
          <Notice title="Pick a record">
            See its match, the rule that fired, the evidence and the arithmetic, or why it became an exception.
          </Notice>
        )}
      </div>
    </div>
  );
}

export default function ExplorerPage({ params, searchParams }: PageProps<"/runs/[runId]/explorer">) {
  return (
    <Suspense fallback={<Loading what="the explorer" />}>
      <Explorer params={params} searchParams={searchParams} />
    </Suspense>
  );
}
