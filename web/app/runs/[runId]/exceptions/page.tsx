import Link from "next/link";
import { Suspense, type ReactNode } from "react";
import { apiFailure } from "@/components/errors";
import { MatchCard } from "@/components/match-card";
import { ReviewForm } from "@/components/review-form";
import { Badge, Loading, Mono, Notice, rise, TextLink, type Tone } from "@/components/ui";
import { api, runPath } from "@/lib/api";
import { count, KIND_LABEL, label, rupees, total, when } from "@/lib/format";
import type { ExceptionView } from "@/lib/types";

const PAGE = 20;
const SHOW = [
  ["todo", "To review"],
  ["done", "Reviewed"],
  ["all", "All"],
] as const;
type Show = (typeof SHOW)[number][0];

function one(value: string | string[] | undefined): string {
  return (Array.isArray(value) ? value[0] : value) ?? "";
}

function statusTone(status: string): Tone {
  if (status === "needs_review") return "warn";
  if (status === "unresolved") return "bad";
  return "neutral";
}

function Row({ x, runId }: { x: ExceptionView; runId: string }) {
  return (
    <li className="rounded-2xl border border-line bg-surface transition-colors hover:border-line-strong">
      <div className="grid gap-4 p-5 sm:grid-cols-[11rem_1fr] sm:gap-6 sm:p-6">
        <div>
          <div className="text-xl font-medium tracking-[-0.03em] tabular-nums text-ink">{rupees(x.amount_at_risk)}</div>
          <div className="eyebrow mt-1 text-faint">at risk · loop {x.loop}</div>
        </div>
        <div className="min-w-0 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="accent">{label(x.category)}</Badge>
            {x.status !== "open" && <Badge tone={statusTone(x.status)}>{label(x.status)}</Badge>}
            <span className="ml-auto text-xs text-faint"><Mono>{x.id}</Mono></span>
          </div>
          <p className="text-sm text-ink">{x.diagnosis || "No diagnosis recorded."}</p>
          <ul className="flex flex-wrap gap-2 text-xs">
            {x.records.map((r) => (
              <li key={`${r.kind}:${r.id}`}>
                <Link href={`/runs/${runId}/explorer?kind=${r.kind}&id=${encodeURIComponent(r.id)}`}
                  className="inline-flex items-center gap-2 rounded-full border border-line px-3 py-1 text-muted transition-colors hover:border-line-strong hover:text-ink">
                  <span>{KIND_LABEL[r.kind]}</span>
                  <Mono>{r.id}</Mono>
                  <span className="tabular-nums text-ink">{rupees(r.amount)}</span>
                </Link>
              </li>
            ))}
          </ul>
          {x.proposal && (
            <details className="group rounded-xl border border-line">
              <summary className="flex cursor-pointer items-center justify-between gap-3 px-4 py-3 text-sm">
                <span>
                  <span className="text-muted">Proposed resolution</span> <Mono>{x.proposal.rule}</Mono>
                </span>
                <span className="eyebrow text-faint group-open:hidden">Show</span>
                <span className="eyebrow hidden text-faint group-open:inline">Hide</span>
              </summary>
              <div className="border-t border-line p-4">
                <MatchCard match={x.proposal} runId={runId} />
              </div>
            </details>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-5 py-4 sm:px-6">
        {x.review ? (
          <span className="flex flex-wrap items-center gap-2 text-sm">
            <Badge tone={x.review.decision === "accept" ? "good" : "bad"}>
              {x.review.decision === "accept" ? "Accepted" : "Rejected"}
            </Badge>
            <span className="text-muted">
              by {x.review.reviewer}, {when(x.review.at)}, audit event #{x.review.seq}
              {x.review.note ? ` · “${x.review.note}”` : ""}
            </span>
          </span>
        ) : (
          <span className="eyebrow text-faint">Not reviewed yet</span>
        )}
        <ReviewForm runId={runId} exceptionId={x.id} />
      </div>
    </li>
  );
}

function Chip({ href, active, children }: { href: string; active: boolean; children: ReactNode }) {
  return (
    <Link href={href} scroll={false} aria-current={active ? "true" : undefined}
      className={`pill px-3 py-1.5 ${active ? "pill-solid" : "text-muted"}`}>
      {children}
    </Link>
  );
}

async function Queue({ params, searchParams }: {
  params: Promise<{ runId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [{ runId }, sp] = await Promise.all([params, searchParams]);
  let queue: ExceptionView[];
  try {
    queue = await api<ExceptionView[]>(runPath(runId, "/exceptions"));
  } catch (error) {
    return apiFailure(error);
  }
  if (queue.length === 0) {
    return <Notice title="Nothing to review">Every record in this run was reconciled automatically.</Notice>;
  }

  const rawShow = one(sp.show);
  const show: Show = rawShow === "done" || rawShow === "all" ? rawShow : "todo";
  const categories = [...new Set(queue.map((x) => x.category))].sort();
  const cat = categories.includes(one(sp.cat)) ? one(sp.cat) : "";
  const inShow = queue.filter((x) => (show === "all" ? true : show === "done" ? x.review : !x.review));
  const shown = cat ? inShow.filter((x) => x.category === cat) : inShow;
  const pages = Math.max(1, Math.ceil(shown.length / PAGE));
  const rawPage = Number.parseInt(one(sp.page) || "1", 10);
  const page = Number.isFinite(rawPage) ? Math.min(Math.max(rawPage, 1), pages) : 1;
  const slice = shown.slice((page - 1) * PAGE, page * PAGE);

  const reviewed = queue.filter((x) => x.review).length;
  const href = (next: { show?: Show; cat?: string; page?: number }) => {
    const q = new URLSearchParams();
    const s = next.show ?? show;
    const c = next.cat ?? cat;
    if (s !== "todo") q.set("show", s);
    if (c) q.set("cat", c);
    if (next.page && next.page > 1) q.set("page", String(next.page));
    const query = q.toString();
    return query ? `?${query}` : "?";
  };
  const counts = (s: Show) => queue.filter((x) => (s === "all" ? true : s === "done" ? x.review : !x.review)).length;

  return (
    <div className="space-y-5">
      <div {...rise(1)} className="rise flex flex-wrap items-end justify-between gap-4">
        <p className="max-w-2xl text-sm text-muted">
          <span className="text-ink">{count(queue.length)} exceptions</span> holding{" "}
          <span className="text-ink">{rupees(total(queue.map((x) => x.amount_at_risk)))}</span>, most money first.{" "}
          {count(reviewed)} reviewed. Accept or reject writes a hash-chained audit event; it never moves money or
          changes the run.
        </p>
      </div>

      <div {...rise(2)} className="rise space-y-3 rounded-2xl border border-line bg-surface p-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="eyebrow mr-1 w-16 text-faint">Show</span>
          {SHOW.map(([key, name]) => (
            <Chip key={key} href={href({ show: key, page: 1 })} active={show === key}>
              {name} <span className="tabular-nums opacity-70">{counts(key)}</span>
            </Chip>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="eyebrow mr-1 w-16 text-faint">Category</span>
          <Chip href={href({ cat: "", page: 1 })} active={!cat}>Any</Chip>
          {categories.map((c) => (
            <Chip key={c} href={href({ cat: c, page: 1 })} active={cat === c}>
              {label(c)} <span className="tabular-nums opacity-70">{inShow.filter((x) => x.category === c).length}</span>
            </Chip>
          ))}
        </div>
      </div>

      {slice.length === 0 ? (
        <Notice title={show === "todo" ? "All caught up" : "Nothing here"}>
          {show === "todo"
            ? "Every exception in this view has a decision. "
            : "No exceptions match these filters. "}
          <TextLink href={href({ show: "all", cat: "", page: 1 })}>Show all exceptions</TextLink>
        </Notice>
      ) : (
        <ol className="space-y-3">
          {slice.map((x) => <Row key={x.id} x={x} runId={runId} />)}
        </ol>
      )}

      {pages > 1 && (
        <nav aria-label="Pages" className="flex flex-wrap items-center justify-between gap-3">
          <span className="eyebrow text-faint">
            {count((page - 1) * PAGE + 1)}–{count(Math.min(page * PAGE, shown.length))} of {count(shown.length)}
          </span>
          <span className="flex gap-2">
            {page > 1 && <Link className="pill" href={href({ page: page - 1 })}>← Previous</Link>}
            {page < pages && <Link className="pill pill-solid" href={href({ page: page + 1 })}>Next →</Link>}
          </span>
        </nav>
      )}
    </div>
  );
}

export default function ExceptionsPage({ params, searchParams }: PageProps<"/runs/[runId]/exceptions">) {
  return (
    <Suspense fallback={<Loading what="the review queue" />}>
      <Queue params={params} searchParams={searchParams} />
    </Suspense>
  );
}
