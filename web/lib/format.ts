// Formatting only. Money arrives as integer paise and rates as integer basis points; these
// helpers use integer arithmetic so nothing is rounded through a float.

const grouping = new Intl.NumberFormat("en-IN");

// BigInt(…) rather than literals such as 0n: the build targets ES2017.
const ZERO = BigInt(0);
const HUNDRED = BigInt(100);

export function rupees(paise: number | bigint): string {
  // BigInt throughout, so a total past 2^53 paise is still exact to the paisa.
  const value = BigInt(paise);
  const sign = value < ZERO ? "−" : "";
  const abs = value < ZERO ? -value : value;
  return `${sign}₹${grouping.format(abs / HUNDRED)}.${String(abs % HUNDRED).padStart(2, "0")}`;
}

/** Sum paise exactly, however large the total. */
export function total(amounts: Iterable<number>): bigint {
  let sum = ZERO;
  for (const amount of amounts) sum += BigInt(amount);
  return sum;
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
