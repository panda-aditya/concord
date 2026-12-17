"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const TABS = [
  ["", "Overview"],
  ["/exceptions", "Exception queue"],
  ["/explorer", "Match explorer"],
  ["/audit", "Audit timeline"],
] as const;

export function RunTabs({ runId }: { runId: string }) {
  const pathname = usePathname();
  const base = `/runs/${runId}`;
  return (
    <nav className="flex gap-1 border-b border-line" aria-label="Run screens">
      {TABS.map(([suffix, name]) => {
        const href = base + suffix;
        const active = pathname === href;
        return (
          <Link
            key={name}
            href={href}
            aria-current={active ? "page" : undefined}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${
              active ? "border-accent font-medium text-ink" : "border-transparent text-muted hover:text-ink"
            }`}
          >
            {name}
          </Link>
        );
      })}
    </nav>
  );
}
