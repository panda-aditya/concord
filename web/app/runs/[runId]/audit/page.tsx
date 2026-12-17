import Link from "next/link";
import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { Badge, Card, Loading, Mono } from "@/components/ui";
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
      <Card title="Hash-chained audit log"
        aside={<span className="text-xs text-muted">{count(page.total)} events, append-only</span>}>
        <p className="mb-4 text-sm text-muted">
          Each event stores the hash of the one before it, so changing, removing or reordering any event breaks
          every hash after it. Verify recomputes the chain from the stored events.
        </p>
        <VerifyButton runId={runId} />
      </Card>
      <Card>
        <ol className="divide-y divide-line">
          {page.events.map((e) => (
            <li key={e.seq} className="py-2">
              <details>
                <summary className="grid cursor-pointer grid-cols-[3.5rem_9rem_5rem_1fr_7rem] items-center gap-3 text-sm">
                  <span className="tabular-nums text-muted">#{e.seq}</span>
                  <span className="text-xs text-muted">{when(e.ts)}</span>
                  <Badge tone={ACTOR_TONE[e.actor as keyof typeof ACTOR_TONE] ?? "neutral"}>{e.actor}</Badge>
                  <span className="min-w-0 truncate">{e.summary}</span>
                  <span className="text-right text-xs text-muted" title={e.hash}><Mono>{short(e.hash)}</Mono></span>
                </summary>
                <div className="mt-3 space-y-2 pl-[4.25rem] text-xs">
                  <div className="text-muted">
                    action <Mono>{e.action}</Mono> · hash <Mono>{e.hash}</Mono> · follows <Mono>{e.prev_hash}</Mono>
                  </div>
                  <pre className="max-h-80 overflow-auto rounded-md bg-page p-3 font-mono text-[0.75rem]">
                    {JSON.stringify(e.payload, null, 2)}
                  </pre>
                </div>
              </details>
            </li>
          ))}
        </ol>
        <nav className="mt-4 flex items-center justify-between text-sm" aria-label="Pages">
          <span className="text-muted">
            Events {count(offset)}–{count(Math.min(offset + PAGE, page.total) - 1)} of {count(page.total)}
          </span>
          <span className="flex gap-3">
            {offset > 0 && <Link className="text-accent" href={`?offset=0`}>First</Link>}
            {offset > 0 && <Link className="text-accent" href={`?offset=${Math.max(0, offset - PAGE)}`}>Previous</Link>}
            {offset + PAGE < page.total && <Link className="text-accent" href={`?offset=${offset + PAGE}`}>Next</Link>}
            {offset < last && <Link className="text-accent" href={`?offset=${last}`}>Latest</Link>}
          </span>
        </nav>
      </Card>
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
