// Formatting only. Money arrives as integer paise and rates as integer basis points; these
// helpers use integer arithmetic so nothing is rounded through a float.

const grouping = new Intl.NumberFormat("en-IN");

export function rupees(paise: number): string {
  const sign = paise < 0 ? "−" : "";
  const abs = Math.abs(paise);
  const rest = abs % 100;
  const whole = (abs - rest) / 100;
  return `${sign}₹${grouping.format(whole)}.${String(rest).padStart(2, "0")}`;
}

export function percent(bps: number): string {
  const rest = bps % 100;
  return `${(bps - rest) / 100}.${String(rest).padStart(2, "0")}%`;
}

export function count(n: number): string {
  return grouping.format(n);
}

export function when(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });
}

export function short(hash: string, n = 10): string {
  return hash.length > n ? `${hash.slice(0, n)}…` : hash;
}

export function label(snake: string): string {
  const words = snake.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const KIND_LABEL: Record<string, string> = {
  ledger: "Ledger entry",
  razorpay_txn: "Razorpay row",
  settlement: "Settlement",
  bank_credit: "Bank credit",
};

export const STAGE_LABEL: Record<string, string> = {
  S1: "S1 exact keys",
  S2: "S2 fuzzy keys",
  S3: "S3 amount + time",
  agent: "Agent",
  human: "Human",
};
