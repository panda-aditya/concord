"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const TABS = [
  ["", "Overview"],
  ["/exceptions", "Review queue"],
  ["/explorer", "Match explorer"],
  ["/audit", "Audit log"],
] as const;

/** The run's screens as a segmented pill control; the queue shows how many exceptions still need a decision. */
export function RunTabs({ runId, open }: { runId: string; open: number | null }) {
  const pathname = usePathname();
  const base = `/runs/${runId}`;
  return (
    <nav aria-label="Run screens" className="-mx-1 overflow-x-auto px-1 pb-1">
      <div className="inline-flex gap-1 rounded-full border border-line bg-surface p-1">
        {TABS.map(([suffix, name]) => {
          const href = base + suffix;
          const active = pathname === href;
          return (
            <Link key={name} href={href} aria-current={active ? "page" : undefined}
              className={`eyebrow flex items-center gap-2 rounded-full px-4 py-2 whitespace-nowrap transition-colors ${
                active ? "bg-ink text-page" : "text-muted hover:bg-track hover:text-ink"}`}>
              {name}
              {suffix === "/exceptions" && open !== null && open > 0 && (
                <span className={`rounded-full px-1.5 py-px text-[0.625rem] tabular-nums ${
                  active ? "bg-accent text-[#0b0c0b]" : "bg-accent-soft text-accent-ink"}`}>
                  {open}
                </span>
              )}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
