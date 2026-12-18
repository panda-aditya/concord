import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";

/** A staggered entrance: pass the item's position on the page. */
export function rise(step: number): { className: string; style: CSSProperties } {
  return { className: "rise", style: { animationDelay: `${step * 60}ms` } };
}

/** "01  LABEL ———": a mono section label with an optional index and a trailing hairline. */
export function Eyebrow({ children, index, rule = false, className = "" }: {
  children: ReactNode; index?: string; rule?: boolean; className?: string;
}) {
  return (
    <div className={`eyebrow flex items-center gap-3 text-muted ${className}`}>
      {index && <span className="text-accent">{index}</span>}
      <span>{children}</span>
      {rule && <span className="h-px w-10 bg-line-strong" aria-hidden />}
    </div>
  );
}

export function Card({ title, children, aside, className = "", style }: {
  title?: string; children: ReactNode; aside?: ReactNode; className?: string; style?: CSSProperties;
}) {
  return (
    <section className={`rounded-2xl border border-line bg-surface p-5 sm:p-6 ${className}`} style={style}>
      {(title || aside) && (
        <div className="mb-5 flex items-center justify-between gap-4">
          {title && <h2 className="eyebrow text-muted">{title}</h2>}
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub, tone = "ink" }: {
  label: string; value: string; sub?: string; tone?: "ink" | "accent";
}) {
  return (
    <div className="min-w-0">
      <div className="eyebrow text-muted">{label}</div>
      <div className={`mt-2 text-2xl font-medium tracking-[-0.03em] tabular-nums whitespace-nowrap sm:text-[1.7rem] ${
        tone === "accent" ? "text-accent-ink" : "text-ink"}`}>
        {value}
      </div>
      {sub && <div className="mt-1 text-xs text-muted">{sub}</div>}
    </div>
  );
}

const TONES = {
  neutral: "border-line-strong text-muted",
  good: "border-transparent bg-good-bg text-good",
  warn: "border-transparent bg-warn-bg text-warn",
  bad: "border-transparent bg-bad-bg text-bad",
  info: "border-transparent bg-info-bg text-info",
  accent: "border-transparent bg-accent-soft text-accent-ink",
} as const;

export type Tone = keyof typeof TONES;

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: Tone }) {
  return (
    <span className={`eyebrow inline-flex items-center rounded-full border px-2 py-0.5 text-[0.625rem] whitespace-nowrap ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function Mono({ children }: { children: ReactNode }) {
  return <span className="font-mono text-[0.8rem]">{children}</span>;
}

export function Notice({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-line-strong p-8">
      <h2 className="text-lg font-medium tracking-tight text-ink">{title}</h2>
      <div className="mt-2 max-w-prose text-sm text-muted">{children}</div>
    </div>
  );
}

export function Loading({ what }: { what: string }) {
  return (
    <div className="space-y-3" role="status" aria-label={`Loading ${what}`}>
      <div className="skeleton h-28 rounded-2xl" />
      <div className="skeleton h-14 rounded-2xl" />
      <div className="skeleton h-14 rounded-2xl" />
      <span className="sr-only">Loading {what}…</span>
    </div>
  );
}

export function TextLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="text-accent-ink underline decoration-accent/40 underline-offset-[3px] transition-colors hover:decoration-accent">
      {children}
    </Link>
  );
}

export function KeyValues({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[minmax(7.5rem,max-content)_1fr] gap-x-5 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="border-t border-line py-2 text-muted">{k}</dt>
          <dd className="min-w-0 border-t border-line py-2 break-words text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Part of a whole as a thin bar with its numbers beside it. */
export function Meter({ value, max, label, tone = "ink" }: {
  value: number; max: number; label: string; tone?: "ink" | "accent" | "good";
}) {
  const width = max === 0 ? 0 : (value / max) * 100; // display geometry only
  const fill = tone === "accent" ? "bg-accent" : tone === "good" ? "bg-good" : "bg-series-1";
  return (
    <div>
      <div className="h-1.5 overflow-hidden rounded-full bg-track">
        <div className={`h-full rounded-full ${fill}`} style={{ width: `${width}%`, minWidth: value > 0 ? 4 : 0 }} />
      </div>
      <div className="mt-1.5 text-xs text-muted">{label}</div>
    </div>
  );
}
