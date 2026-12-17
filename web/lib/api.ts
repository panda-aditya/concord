// The dashboard talks to the Concord API from the server only; the browser never sees it.
const API = (process.env.CONCORD_API ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function detail(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    return JSON.stringify(body.detail ?? body);
  } catch {
    return res.statusText;
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, { cache: "no-store", ...init });
  } catch {
    throw new ApiError(503, `The Concord API isn't reachable at ${API}. Start it with \`concord serve --db <store>\`.`);
  }
  if (!res.ok) throw new ApiError(res.status, await detail(res));
  return exact<T>(await res.text());
}

/**
 * Parse a response, refusing any number a JavaScript number can't hold exactly. The API sends
 * paise and basis points as integers only; one past 2^53 (₹90 trillion) would be rounded
 * silently by JSON.parse, so it fails loudly here instead.
 */
export function exact<T>(text: string): T {
  return JSON.parse(text, (_key, value: unknown) => {
    if (typeof value === "number" && !Number.isSafeInteger(value)) {
      throw new ApiError(502, `The API sent ${value}, which can't be shown exactly; no amount was rounded.`);
    }
    return value;
  }) as T;
}

export function runPath(runId: string, rest = ""): string {
  if (!/^run_[0-9a-f]{16}$/.test(runId)) throw new ApiError(404, `no run ${runId}`);
  return `/runs/${runId}${rest}`;
}
