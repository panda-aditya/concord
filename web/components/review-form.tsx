"use client";

import { useActionState, useEffect, useState } from "react";
import { reviewException, type ReviewState } from "@/app/actions";

const NAME_KEY = "concord.reviewer";

export function ReviewForm({ runId, exceptionId }: { runId: string; exceptionId: string }) {
  const [state, action, pending] = useActionState<ReviewState, FormData>(
    reviewException.bind(null, runId, exceptionId),
    { ok: true, message: "" },
  );
  const [reviewer, setReviewer] = useState("");
  useEffect(() => {
    // Remembered in this browser only, so a reviewer types their name once.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setReviewer(window.localStorage.getItem(NAME_KEY) ?? "");
  }, []);

  return (
    <form action={action} className="flex flex-wrap items-center gap-2">
      <input
        name="reviewer"
        value={reviewer}
        onChange={(e) => {
          setReviewer(e.target.value);
          window.localStorage.setItem(NAME_KEY, e.target.value);
        }}
        placeholder="Your name"
        aria-label="Reviewer"
        maxLength={80}
        className="w-32 rounded-md border border-line bg-page px-2 py-1 text-sm"
      />
      <input name="note" placeholder="Note (optional)" aria-label="Note" maxLength={2000}
        className="w-44 rounded-md border border-line bg-page px-2 py-1 text-sm" />
      <button type="submit" name="decision" value="accept" disabled={pending}
        className="rounded-md bg-good px-3 py-1 text-sm font-medium text-surface disabled:opacity-50">
        Accept
      </button>
      <button type="submit" name="decision" value="reject" disabled={pending}
        className="rounded-md border border-line px-3 py-1 text-sm font-medium text-bad disabled:opacity-50">
        Reject
      </button>
      {state.message && (
        <span role="status" className={`text-xs ${state.ok ? "text-good" : "text-bad"}`}>
          {state.message}
        </span>
      )}
    </form>
  );
}
