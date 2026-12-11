"use server";

import { redirect } from "next/navigation";
import { api, ApiError, ApiUnavailableError } from "@/lib/api";
import { flagOn, getFlags } from "@/lib/flags";
import { isMarketHref, MAX_QUERY_LENGTH, parseRefine, searchBody, type SearchResult } from "@/lib/search";

/**
 * Market search (F13). The phrase is posted to the API in a JSON body, never put in a URL:
 * free text can hold a crisis disclosure, and URLs end up in the shared proxy's logs, in
 * browser history and in `Referer` headers. A resolved answer opens the market's page, whose
 * address holds only catalogue ids and a market key.
 *
 * `seq` changes with every answer, so the page can move focus to the new result.
 */
export type SearchState = { seq: number; q: string; result?: SearchResult; error?: string };

const NOT_AVAILABLE = "Search is not available.";

function describe(error: unknown): string {
  if (error instanceof ApiUnavailableError) return "OddVex can't reach its data service right now. Try again in a moment.";
  if (error instanceof ApiError) {
    if (error.status === 404 && error.code === "feature_disabled") return NOT_AVAILABLE;
    if (error.message) return error.message;
  }
  return "The search could not be completed. Try again.";
}

export async function searchMarkets(previous: SearchState, form: FormData): Promise<SearchState> {
  const seq = previous.seq + 1;
  const q = String(form.get("q") ?? "").slice(0, MAX_QUERY_LENGTH);
  if (!flagOn(await getFlags(), "market_search")) return { seq, q, error: NOT_AVAILABLE };
  if (!q.trim()) return { seq, q, error: "Type a player or a team and a market." };
  // A choice applies to the phrase it was offered for. If the phrase was edited since, the
  // choice is dropped and the new phrase is searched as it is.
  const refineField = form.get("refine");
  const answered = String(form.get("answered") ?? "");
  let refine = null;
  if (refineField !== null && answered === q) {
    refine = parseRefine(refineField);
    if (refine === null) return { seq, q, error: "This choice is no longer available. Search again." };
  }
  let result: SearchResult;
  try {
    result = await api<SearchResult>("/v1/search/markets", { method: "POST", body: searchBody(q, refine), auth: true });
  } catch (error) {
    return { seq, q, error: describe(error) };
  }
  const href = result.target?.href;
  if (result.status === "resolved" && isMarketHref(href)) redirect(href);
  return { seq, q, result };
}
