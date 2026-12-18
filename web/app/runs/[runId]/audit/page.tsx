import Link from "next/link";
import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { Badge, Loading, Mono, rise } from "@/components/ui";
import { VerifyButton } from "@/components/verify-button";
import { api, runPath } from "@/lib/api";
import { count, short, when } from "@/lib/format";
import type { AuditPage } from "@/lib/types";

const PAGE = 100;

const ACTOR_TONE = { system: "neutral", stage: "info", agent: "warn", human: "good" } as const;

async function Timeline({ params, searchParams }: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [{ runId }, sp] = await Promise.all([params, searchParams]);
  const raw = Number.parseInt(String(sp.offset ?? "0"), 10);
  const offset = Number.isFinite(raw) && raw > 0 ? raw : 0;
  let page: AuditPage;
  try {
    page = await api<AuditPage>(runPath(runId, `/audit?offset=${offset}&limit=${PAGE}`));
  } catch (error) {
    return apiFailure(error);
  }
  const last = Math.max(0, page.total - PAGE);
  return (
    <div className="space-y-4">
      <section {...rise(1)} className="rise grid gap-6 rounded-2xl border border-line bg-surface p-6 sm:grid-cols-[1fr_auto] sm:items-center">
        <div>
          <div className="eyebrow text-muted">Hash-chained · append-only</div>
          <div className="mt-2 text-3xl font-medium tracking-[-0.03em] tabular-nums">{count(page.total)} events</div>
          <p className="mt-2 max-w-2xl text-sm text-muted">
            Each event stores the hash of the one before it, so changing, removing or reordering any event breaks
            every hash after it. Verify recomputes the chain from the stored events.
          </p>
        </div>
        <VerifyButton runId={runId} />
      </section>

      <section {...rise(2)} className="rise rounded-2xl border border-line bg-surface">
        <div className="eyebrow hidden grid-cols-[3.5rem_10rem_5.5rem_1fr_7rem] gap-3 border-b border-line px-5 py-3 text-faint md:grid">
          <span>Seq</span><span>When</span><span>Actor</span><span>What happened</span><span className="text-right">Hash</span>
        </div>
        <ol>
          {page.events.map((e) => (
            <li key={e.seq} className="border-b border-line last:border-b-0">
              <details className="group">
                <summary className="grid cursor-pointer grid-cols-[3.5rem_1fr_auto] items-center gap-3 px-5 py-3 text-sm transition-colors hover:bg-track md:grid-cols-[3.5rem_10rem_5.5rem_1fr_7rem]">
                  <span className="tabular-nums text-faint">#{e.seq}</span>
                  <span className="hidden text-xs text-muted md:block">{when(e.ts)}</span>
                  <span className="hidden md:block">
                    <Badge tone={ACTOR_TONE[e.actor as keyof typeof ACTOR_TONE] ?? "neutral"}>{e.actor}</Badge>
                  </span>
                  <span className="min-w-0 truncate">{e.summary}</span>
                  <span className="text-right text-xs text-faint" title={e.hash}><Mono>{short(e.hash)}</Mono></span>
                </summary>
                <div className="space-y-2 bg-track px-5 pt-1 pb-4 text-xs md:pl-[5.25rem]">
                  <div className="text-muted md:hidden">{when(e.ts)} · {e.actor}</div>
                  <div className="text-muted break-all">
                    action <Mono>{e.action}</Mono> · hash <Mono>{e.hash}</Mono> · follows <Mono>{e.prev_hash}</Mono>
                  </div>
                  <pre className="max-h-80 overflow-auto rounded-xl border border-line bg-page p-3 font-mono text-[0.75rem]">
                    {JSON.stringify(e.payload, null, 2)}
                  </pre>
                </div>
              </details>
            </li>
          ))}
        </ol>
      </section>

      <nav className="flex flex-wrap items-center justify-between gap-3" aria-label="Pages">
        <span className="eyebrow text-faint">
          Events {count(offset)}–{count(Math.min(offset + PAGE, page.total) - 1)} of {count(page.total)}
        </span>
        <span className="flex flex-wrap gap-2">
          {offset > 0 && <Link className="pill" href={`?offset=0`}>First</Link>}
          {offset > 0 && <Link className="pill" href={`?offset=${Math.max(0, offset - PAGE)}`}>← Previous</Link>}
          {offset + PAGE < page.total && <Link className="pill pill-solid" href={`?offset=${offset + PAGE}`}>Next →</Link>}
          {offset < last && <Link className="pill" href={`?offset=${last}`}>Latest</Link>}
        </span>
      </nav>
    </div>
  );
}

export default function AuditPageScreen({ params, searchParams }: PageProps<"/runs/[runId]/audit">) {
  return (
    <Suspense fallback={<Loading what="the audit log" />}>
      <Timeline params={params} searchParams={searchParams} />
    </Suspense>
  );
}
