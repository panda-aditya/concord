import { notFound } from "next/navigation";
import { ApiError } from "@/lib/api";
import { Notice } from "@/components/ui";

/** Turn an API failure into a page: 404s become Next's not-found page, the rest a notice. */
export function apiFailure(error: unknown) {
  if (error instanceof ApiError && error.status === 404) notFound();
  if (error instanceof ApiError) {
    return (
      <Notice title={error.status === 503 ? "API not running" : `API error ${error.status}`}>
        {error.message}
      </Notice>
    );
  }
  throw error;
}
