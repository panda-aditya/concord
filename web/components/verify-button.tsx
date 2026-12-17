"use client";

import { useActionState } from "react";
import { verifyChain, type VerifyState } from "@/app/actions";

export function VerifyButton({ runId }: { runId: string }) {
  const [state, action, pending] = useActionState<VerifyState>(verifyChain.bind(null, runId), null);
  return (
    <form action={action} className="flex flex-wrap items-center gap-3">
      <button type="submit" disabled={pending}
        className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-surface disabled:opacity-50">
        {pending ? "Verifying…" : "Verify chain"}
      </button>
      <span role="status" className="text-sm">
        {state === null ? null : "error" in state ? (
          <span className="text-bad">{state.error}</span>
        ) : state.ok ? (
          <span className="text-good">✓ Chain intact: {state.events} events, every hash checks out.</span>
        ) : (
          <span className="text-bad">✗ Chain broken: {state.problems.join("; ")}</span>
        )}
      </span>
    </form>
  );
}
