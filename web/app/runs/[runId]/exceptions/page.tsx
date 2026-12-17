import { Suspense } from "react";
import { apiFailure } from "@/components/errors";
import { MatchCard } from "@/components/match-card";
import { ReviewForm } from "@/components/review-form";
import { Badge, Card, Loading, Mono, Notice, TextLink } from "@/components/ui";
import { api, runPath } from "@/lib/api";
import { count, KIND_LABEL, label, rupees, when } from "@/lib/format";
import type { ExceptionView } from "@/lib/types";

function statusTone(status: string) {
  if (status === "needs_review") return "warn" as const;
  if (status === "unresolved") return "bad" as const;
  return "neutral" as const;
}

function Row({ x, runId }: { x: ExceptionView; runId: string }) {
  return (
    <li className="rounded-xl border border-line bg-surface p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-lg font-semibold tabular-nums">{rupees(x.amount_at_risk)}</span>
            <Badge tone="info">{label(x.category)}</Badge>
            <Badge tone={statusTone(x.status)}>{label(x.status)}</Badge>
            <span className="text-xs text-muted">Loop {x.loop}</span>
          </div>
          <p className="text-sm text-ink">{x.diagnosis || "No diagnosis recorded."}</p>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
            {x.records.map((r) => (
              <span key={`${r.kind}:${r.id}`}>
                {KIND_LABEL[r.kind]}{" "}
                <TextLink href={`/runs/${runId}/explorer?kind=${r.kind}&id=${encodeURIComponent(r.id)}`}>
                  <Mono>{r.id}</Mono>
                </TextLink>{" "}
                {rupees(r.amount)}
              </span>
            ))}
          </div>
        </div>
        <div className="text-right text-xs text-muted">
          <Mono>{x.id}</Mono>
        </div>
      </div>

      {x.proposal && (
        <details className="mt-4 rounded-lg border border-line p-4">
          <summary className="cursor-pointer text-sm font-medium">
            Proposed resolution: <Mono>{x.proposal.rule}</Mono>
          </summary>
          <div className="mt-4">
            <MatchCard match={x.proposal} runId={runId} />
          </div>
        </details>
      )}

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
        {x.review ? (
          <span className="text-sm">
            <Badge tone={x.review.decision === "accept" ? "good" : "bad"}>
              {x.review.decision === "accept" ? "Accepted" : "Rejected"}
            </Badge>{" "}
            <span className="text-muted">
              by {x.review.reviewer}, {when(x.review.at)}, audit event #{x.review.seq}
              {x.review.note ? ` · “${x.review.note}”` : ""}
            </span>
          </span>
        ) : (
          <span className="text-sm text-muted">Not reviewed yet.</span>
        )}
        <ReviewForm runId={runId} exceptionId={x.id} />
      </div>
    </li>
  );
}

async function Queue({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  let queue: ExceptionView[];
  try {
    queue = await api<ExceptionView[]>(runPath(runId, "/exceptions"));
  } catch (error) {
    return apiFailure(error);
  }
  if (queue.length === 0) {
    return <Notice title="Nothing to review">Every record in this run was reconciled automatically.</Notice>;
  }
  const atRisk = queue.reduce((sum, x) => sum + x.amount_at_risk, 0);
  const reviewed = queue.filter((x) => x.review).length;
  return (
    <div className="space-y-4">
      <Card>
        <p className="text-sm text-muted">
          {count(queue.length)} exceptions holding <span className="text-ink">{rupees(atRisk)}</span>, most money
          first. {count(reviewed)} reviewed. Accept or reject writes a hash-chained audit event; it never moves money
          or changes the run.
        </p>
      </Card>
      <ol className="space-y-3">
        {queue.map((x) => (
          <Row key={x.id} x={x} runId={runId} />
        ))}
      </ol>
    </div>
  );
}

export default function ExceptionsPage({ params }: PageProps<"/runs/[runId]/exceptions">) {
  return (
    <Suspense fallback={<Loading what="the exception queue" />}>
      <Queue params={params} />
    </Suspense>
  );
}
