import type { Schemas } from "@oddvex/types";

/**
 * Sync inbox (F02) helpers for the web page. The API writes every sentence and sends every
 * figure as stored; nothing here computes a number. These only choose labels and paths.
 */
export type Inbox = Schemas["InboxOut"];
export type InboxException = Schemas["InboxExceptionOut"];
export type InboxAccount = Schemas["InboxAccountOut"];
export type InboxBet = Schemas["InboxBetOut"];
export type InboxResolution = Schemas["InboxResolutionOut"];
export type InboxResolutionPage = Schemas["InboxResolutionPageOut"];
export type InboxAction = "correct" | "dismiss";

/** The API path that performs `action` on an exception. */
export function actionPath(exceptionId: string, action: InboxAction): string {
  return `/v1/sync/inbox/exceptions/${encodeURIComponent(exceptionId)}/${action}`;
}

/** The API path that undoes a resolution. */
export function revertPath(resolutionId: string): string {
  return `/v1/sync/inbox/resolutions/${encodeURIComponent(resolutionId)}/revert`;
}

/**
 * What the live region announces once an action has been saved: what was done to this kind of item (from the
 * saved entry the API returned), or that it was undone.
 */
export function outcomeMessage(saved: Pick<InboxResolution, "action" | "kind"> | "revert"): string {
  if (saved === "revert") return "Undone. The item is back as it was.";
  return `${resolutionLabel(saved)}. You can undo it in History.`;
}

/**
 * "3 open: 1 with dates not imported, 1 likely duplicate, 1 grading disagreement". The figures are the API's
 * (`total` is every open exception when no kind is asked for); nothing is added up here.
 */
export function openLine(inbox: Pick<Inbox, "total" | "counts">): string {
  const { gap, duplicate, grading } = inbox.counts;
  return `${inbox.total} open: ${gap} with dates not imported, ${duplicate} likely ${duplicate === 1 ? "duplicate" : "duplicates"}, ${grading} grading ${grading === 1 ? "disagreement" : "disagreements"}`;
}

/** When the page holds fewer exceptions than are open: "Showing the first 200 of 250. Handle these to see the rest." */
export function shownNote(inbox: Pick<Inbox, "total" | "exceptions">): string | null {
  return inbox.total > inbox.exceptions.length ? `Showing the first ${inbox.exceptions.length} of ${inbox.total}. Handle these to see the rest.` : null;
}

/** Dates are UTC calendar dates: shown as they are, never shifted into a local zone. */
export function formatDate(isoDate: string): string {
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }).format(new Date(`${isoDate}T00:00:00Z`));
}

export function formatDateRange(range: { from_date: string; to_date: string }): string {
  return range.from_date === range.to_date ? formatDate(range.from_date) : `${formatDate(range.from_date)} to ${formatDate(range.to_date)}`;
}

const ORIGIN: Record<InboxBet["origin"], string> = {
  source: "Sent by the source",
  sync: "Imported",
  manual: "Entered by hand",
};

export function originLabel(origin: InboxBet["origin"]): string {
  return ORIGIN[origin];
}

const RESULT: Record<string, string> = {
  won: "Won",
  lost: "Lost",
  push: "Push",
  void: "Void",
  half_won: "Half won",
  half_lost: "Half lost",
  cashout: "Cashed out",
};

/** A bet's state in words (never colour alone). */
export function stateLabel(bet: Pick<InboxBet, "status" | "result">): string {
  if (bet.status !== "settled") return "Pending";
  return bet.result ? (RESULT[bet.result] ?? bet.result) : "Settled";
}

const KIND_LABEL: Record<InboxException["kind"], string> = { gap: "Dates", duplicate: "Duplicate", grading: "Grading" };

export function kindLabel(kind: InboxException["kind"]): string {
  return KIND_LABEL[kind];
}

const DISMISSED: Record<InboxException["kind"], string> = {
  gap: "Marked as checked",
  duplicate: "Kept both bets",
  grading: "Kept your record as it was",
};

/** What a history entry did, in words that fit its kind and action. */
export function resolutionLabel(item: Pick<InboxResolution, "action" | "kind">): string {
  if (item.action === "dismiss") return DISMISSED[item.kind];
  return item.kind === "duplicate" ? "Removed the bet entered by hand" : "Recorded as the source did";
}
