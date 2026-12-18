import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { MatchCard } from "@/components/match-card";
import { Badge, Card, KeyValues, Loading, Mono, Notice, rise, TextLink } from "@/components/ui";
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
  if (rows.length === 0) return <p className="px-2 py-4 text-sm text-muted">No records match “{q}”.</p>;
  return (
    <ul className="space-y-0.5 text-sm">
      {rows.map((r) => {
        const selected = r.kind === kind && r.id === id;
        return (
          <li key={`${r.kind}:${r.id}`}>
            <a href={`?q=${encodeURIComponent(q)}&kind=${r.kind}&id=${encodeURIComponent(r.id)}`}
              aria-current={selected ? "true" : undefined}
              className={`flex items-center justify-between gap-3 rounded-xl px-3 py-2 transition-colors ${
                selected ? "bg-ink text-page" : "hover:bg-track"}`}>
              <span className="min-w-0">
                <span className={`eyebrow block text-[0.625rem] ${selected ? "opacity-70" : "text-faint"}`}>
                  {KIND_LABEL[r.kind]}
                </span>
                <span className="block truncate"><Mono>{r.id}</Mono></span>
              </span>
              <span className="flex shrink-0 items-center gap-2">
                <span className="tabular-nums">{rupees(r.amount)}</span>
                <span className={`size-2 rounded-full ${r.match_id ? "bg-good" : r.exception_ids.length > 0 ? "bg-accent" : "bg-faint"}`}
                  title={r.match_id ? "matched" : r.exception_ids.length > 0 ? "in an exception" : "not matched"} />
                <span className="sr-only">{r.match_id ? "matched" : r.exception_ids.length > 0 ? "in an exception" : "not matched"}</span>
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
    <div className="space-y-4">
      <section {...rise(1)} className="rise rounded-2xl border border-line bg-surface p-5 sm:p-6">
        <div className="eyebrow text-muted">{KIND_LABEL[r.kind]}</div>
        <div className="mt-2 flex flex-wrap items-end justify-between gap-3">
          <h2 className="font-mono text-lg break-all text-ink">{r.id}</h2>
          <div className="text-3xl font-medium tracking-[-0.03em] tabular-nums">{rupees(r.amount)}</div>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {d.match ? <Badge tone="good">Matched</Badge> : <Badge tone="accent">Not matched automatically</Badge>}
          {d.exceptions.length > 0 && <Badge tone="accent">In {d.exceptions.length} exception{d.exceptions.length > 1 ? "s" : ""}</Badge>}
        </div>
        <div className="mt-5">
          <KeyValues rows={Object.entries(r.details).map(([k, v]) => [label(k), show(v, k)])} />
        </div>
      </section>
      {d.exceptions.map((x) => (
        <section key={x.id} {...rise(2)} className="rise rounded-2xl border border-accent/30 bg-accent-soft p-5 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="eyebrow text-accent-ink">Exception · {label(x.category)}</span>
            <span className="tabular-nums text-sm text-ink">{rupees(x.amount_at_risk)} at risk</span>
          </div>
          <p className="mt-3 text-sm text-ink">{x.diagnosis}</p>
          <p className="mt-3 text-xs text-muted">
            <Mono>{x.id}</Mono> · {label(x.status)} ·{" "}
            <TextLink href={`/runs/${runId}/exceptions?show=all&cat=${encodeURIComponent(x.category)}`}>review in the queue</TextLink>
          </p>
        </section>
      ))}
      <Card title="Match" {...rise(3)}>
        {d.match ? (
          <MatchCard match={d.match} runId={runId} focus={r.id} />
        ) : (
          <p className="text-sm text-muted">Not matched automatically{d.exceptions.length > 0 ? "; see the exception above." : "."}</p>
        )}
      </Card>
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
    <div className="grid items-start gap-4 lg:grid-cols-[22rem_1fr]">
      <section {...rise(1)} className="rise rounded-2xl border border-line bg-surface p-4 lg:sticky lg:top-20">
        <form className="mb-3 flex gap-2" role="search">
          <input name="q" defaultValue={q} placeholder="Id, receipt, UTR or narration" aria-label="Search records"
            className="field min-w-0 flex-1" />
          <button className="pill pill-solid">Search</button>
        </form>
        <div className="eyebrow mb-2 flex items-center justify-between px-2 text-faint">
          <span>{q ? `Results for “${q}”` : "Records in exceptions first"}</span>
          <span className="flex items-center gap-3 normal-case tracking-normal">
            <span className="flex items-center gap-1"><span className="size-1.5 rounded-full bg-good" />matched</span>
            <span className="flex items-center gap-1"><span className="size-1.5 rounded-full bg-accent" />exception</span>
          </span>
        </div>
        <div className="max-h-[70vh] overflow-y-auto">
          <Suspense fallback={<Loading what="records" />}>
            <Results runId={runId} q={q} kind={kind} id={id} />
          </Suspense>
        </div>
      </section>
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
