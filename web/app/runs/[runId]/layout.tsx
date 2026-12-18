import Link from "next/link";
import { Suspense } from "react";
import { RunTabs } from "@/components/run-tabs";
import { Mono } from "@/components/ui";
import { api, runPath } from "@/lib/api";
import { label, when } from "@/lib/format";
import type { RunOverview } from "@/lib/types";

async function Header({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  // The title and the queue count are nice to have: if the API is down, the page below says so.
  let o: RunOverview | null = null;
  try {
    o = await api<RunOverview>(runPath(runId));
  } catch {
    o = null;
  }
  const open = o ? o.exceptions - o.reviewed : null;
  return (
    <div className="rise mb-8 space-y-6">
      <div className="space-y-3">
        <div className="eyebrow flex items-center gap-2 text-muted">
          <Link href="/" className="transition-colors hover:text-ink">← Runs</Link>
          <span aria-hidden>/</span>
          <Mono>{runId}</Mono>
        </div>
        <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
          <h1 className="text-3xl font-medium tracking-[-0.04em] text-ink sm:text-5xl">
            {o?.label ? label(o.label) : "Run"}
            <span className="text-accent">.</span>
          </h1>
          {o && (
            <p className="text-sm text-muted">
              Recorded {when(o.recorded_at)} · matcher v{o.matcher_version}
            </p>
          )}
        </div>
      </div>
      <RunTabs runId={runId} open={open} />
    </div>
  );
}

export default function RunLayout({ children, params }: LayoutProps<"/runs/[runId]">) {
  return (
    <>
      <Suspense fallback={<div className="skeleton mb-8 h-36 rounded-2xl" />}>
        <Header params={params} />
      </Suspense>
      {children}
    </>
  );
}
