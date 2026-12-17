import Link from "next/link";
import { Suspense } from "react";
import { RunTabs } from "@/components/run-tabs";
import { Mono } from "@/components/ui";

async function Header({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  return (
    <div className="mb-6 space-y-4">
      <div className="text-sm text-muted">
        <Link href="/" className="hover:text-ink">
          Runs
        </Link>{" "}
        / <Mono>{runId}</Mono>
      </div>
      <RunTabs runId={runId} />
    </div>
  );
}

export default function RunLayout({ children, params }: LayoutProps<"/runs/[runId]">) {
  return (
    <>
      <Suspense fallback={<div className="mb-6 h-20" />}>
        <Header params={params} />
      </Suspense>
      {children}
    </>
  );
}
