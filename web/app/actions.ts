"use server";

import { refresh } from "next/cache";
import { api, ApiError, runPath } from "@/lib/api";
import type { VerifyResult } from "@/lib/types";

export interface ReviewState {
  ok: boolean;
  message: string;
}

/** Record a reviewer's accept or reject on an exception. The API appends an audit event and
 * nothing else: no money moves and the run itself doesn't change. */
export async function reviewException(
  runId: string,
  exceptionId: string,
  _previous: ReviewState,
  form: FormData,
): Promise<ReviewState> {
  const decision = form.get("decision");
  const reviewer = String(form.get("reviewer") ?? "").trim();
  const note = String(form.get("note") ?? "").trim();
  if (decision !== "accept" && decision !== "reject") return { ok: false, message: "Choose accept or reject." };
  if (!reviewer) return { ok: false, message: "Enter your name: the audit log records who decided." };
  try {
    await api(runPath(runId, `/exceptions/${encodeURIComponent(exceptionId)}/review`), {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ decision, reviewer: reviewer.slice(0, 80), note: note.slice(0, 2000) }),
    });
  } catch (error) {
    return { ok: false, message: error instanceof ApiError ? error.message : "The review wasn't recorded." };
  }
  refresh();
  return { ok: true, message: `${decision === "accept" ? "Accepted" : "Rejected"} and logged.` };
}

export type VerifyState = VerifyResult | { error: string } | null;

/** Check the run's hash chain. Reads only. */
export async function verifyChain(runId: string): Promise<VerifyState> {
  try {
    return await api<VerifyResult>(runPath(runId, "/verify"));
  } catch (error) {
    return { error: error instanceof ApiError ? error.message : "The check didn't run." };
  }
}
