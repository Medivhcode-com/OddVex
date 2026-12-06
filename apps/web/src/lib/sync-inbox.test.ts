import { describe, expect, it } from "vitest";
import { actionPath, formatDate, formatDateRange, openLine, outcomeMessage, resolutionLabel, revertPath, shownNote, stateLabel } from "@/lib/sync-inbox";

describe("sync inbox helpers", () => {
  it("builds the action and undo paths", () => {
    expect(actionPath("grading_0123456789abcdef0123456789abcdef", "correct")).toBe("/v1/sync/inbox/exceptions/grading_0123456789abcdef0123456789abcdef/correct");
    expect(actionPath("gap_x", "dismiss")).toBe("/v1/sync/inbox/exceptions/gap_x/dismiss");
    expect(revertPath("abc")).toBe("/v1/sync/inbox/resolutions/abc/revert");
  });

  it("shows UTC dates as they are, whatever the local zone", () => {
    expect(formatDate("2026-01-25")).toBe("Jan 25, 2026");
    expect(formatDateRange({ from_date: "2026-01-25", to_date: "2026-01-28" })).toBe("Jan 25, 2026 to Jan 28, 2026");
    expect(formatDateRange({ from_date: "2026-01-25", to_date: "2026-01-25" })).toBe("Jan 25, 2026");
  });

  it("says how many are open from the API's figures, and when the page shows only some", () => {
    expect(openLine({ total: 3, counts: { gap: 1, duplicate: 1, grading: 1 } })).toBe(
      "3 open: 1 with dates not imported, 1 likely duplicate, 1 grading disagreement",
    );
    expect(openLine({ total: 5, counts: { gap: 0, duplicate: 2, grading: 3 } })).toBe(
      "5 open: 0 with dates not imported, 2 likely duplicates, 3 grading disagreements",
    );
    const page = (count: number) => Array.from({ length: count }, () => ({}) as Parameters<typeof shownNote>[0]["exceptions"][number]);
    expect(shownNote({ total: 250, exceptions: page(200) })).toBe("Showing the first 200 of 250. Handle these to see the rest.");
    expect(shownNote({ total: 2, exceptions: page(2) })).toBeNull();
  });

  it("puts state in words", () => {
    expect(stateLabel({ status: "pending", result: null })).toBe("Pending");
    expect(stateLabel({ status: "settled", result: "half_won" })).toBe("Half won");
  });

  it("names what each history entry did", () => {
    expect(resolutionLabel({ action: "dismiss", kind: "gap" })).toBe("Marked as checked");
    expect(resolutionLabel({ action: "correct", kind: "duplicate" })).toBe("Removed the bet entered by hand");
    expect(resolutionLabel({ action: "correct", kind: "grading" })).toBe("Recorded as the source did");
    expect(resolutionLabel({ action: "dismiss", kind: "duplicate" })).toBe("Kept both bets");
    expect(resolutionLabel({ action: "dismiss", kind: "grading" })).toBe("Kept your record as it was");
    expect(outcomeMessage("revert")).toContain("Undone");
  });

  it("announces what was done to each kind of item, never 'checked' for a kept record", () => {
    expect(outcomeMessage({ action: "dismiss", kind: "gap" })).toBe("Marked as checked. You can undo it in History.");
    expect(outcomeMessage({ action: "dismiss", kind: "duplicate" })).toBe("Kept both bets. You can undo it in History.");
    expect(outcomeMessage({ action: "dismiss", kind: "grading" })).toBe("Kept your record as it was. You can undo it in History.");
    expect(outcomeMessage({ action: "correct", kind: "grading" })).toBe("Recorded as the source did. You can undo it in History.");
    expect(outcomeMessage({ action: "correct", kind: "duplicate" })).toBe("Removed the bet entered by hand. You can undo it in History.");
  });
});
