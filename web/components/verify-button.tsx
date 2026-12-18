"use client";

import { useActionState } from "react";
import { verifyChain, type VerifyState } from "@/app/actions";
import { count } from "@/lib/format";

export function VerifyButton({ runId }: { runId: string }) {
  const [state, action, pending] = useActionState<VerifyState>(verifyChain.bind(null, runId), null);
  return (
    <form action={action} className="flex flex-wrap items-center gap-3">
      <button type="submit" disabled={pending} className="pill pill-solid">
        {pending ? "Verifying…" : "Verify chain"}
      </button>
      <span role="status" className="text-sm">
        {state === null ? null : "error" in state ? (
          <span className="text-bad">{state.error}</span>
        ) : state.ok ? (
          <span className="text-good">✓ Chain intact: {count(state.events)} events, every hash checks out.</span>
        ) : (
          <span className="text-bad">✗ Chain broken: {state.problems.join("; ")}</span>
        )}
      </span>
    </form>
  );
}
