import { describe, expect, it } from "vitest";
import type { Schemas } from "@oddvex/types";
import { ERASES_NOTE, NO_COMPARISON, stressFooter, stressLines, stressSummary } from "./consensus-stress";

type Stress = Schemas["ConsensusStressOut"];
type Book = Schemas["StressBookOut"];

function book(key: string, over: Partial<Book> = {}): Book {
  return {
    sportsbook: { key, name: key.charAt(0).toUpperCase() + key.slice(1) },
    role: "consensus",
    last_updated: "2026-03-14T19:28:00Z",
    age_seconds: 120,
    no_vig_probability: 0.386048,
    best_book_without_key: "northline",
    consensus_without: 0.420621,
    edge_without: 0.051553,
    erases: false,
    ...over,
  };
}

function stress(over: Partial<Stress> = {}, books: Book[] = [book("northline", { role: "best", best_book_without_key: "cardinal" }), book("cardinal"), book("summit"), book("kestrel"), book("blueharbor")]): Stress {
  return { as_of: "2026-03-14T19:30:00Z", books, coverage_min_books: 4, thin_coverage: false, one_book_erases: false, fragile: false, ...over };
}

describe("stressSummary", () => {
  it("is null without a stress member", () => {
    expect(stressSummary({ books_in_consensus: 4, stress: undefined })).toBeNull();
    expect(stressSummary({ books_in_consensus: 4, stress: null })).toBeNull();
  });
  it("names each reason for fragility, and the sturdy case with the number of books", () => {
    expect(stressSummary({ books_in_consensus: 4, stress: stress({ one_book_erases: true, fragile: true }) })).toBe(
      "Fragile: without one book, the best price no longer beats the consensus",
    );
    expect(stressSummary({ books_in_consensus: 3, stress: stress({ thin_coverage: true, fragile: true }) })).toBe("Fragile: 3 books in the consensus, fewer than 4");
    expect(stressSummary({ books_in_consensus: 2, stress: stress({ thin_coverage: true, one_book_erases: true, fragile: true }) })).toBe(
      "Fragile: few books, and without one book the best price no longer beats the consensus",
    );
    expect(stressSummary({ books_in_consensus: 4, stress: stress() })).toBe("The best price still beats the consensus with any one of these 5 books removed");
  });
  it("holds no threshold: it follows coverage_min_books and the booleans", () => {
    // Four books in the consensus, a minimum of 5: thin, and the 5 comes from the API.
    expect(stressSummary({ books_in_consensus: 4, stress: stress({ coverage_min_books: 5, thin_coverage: true, fragile: true }) })).toBe(
      "Fragile: 4 books in the consensus, fewer than 5",
    );
    // Three books but the API says coverage is not thin: no thin verdict.
    const three = [book("northline", { role: "best" }), book("cardinal"), book("summit"), book("kestrel")];
    expect(stressSummary({ books_in_consensus: 3, stress: stress({ thin_coverage: false }, three) })).toBe(
      "The best price still beats the consensus with any one of these 4 books removed",
    );
  });
});

describe("stressLines", () => {
  it("formats what the API gives, names the best book without it from the books, and marks an erasing removal", () => {
    const lines = stressLines(
      stress({ one_book_erases: true, fragile: true }, [
        book("northline", { role: "best", age_seconds: 60, best_book_without_key: "blueharbor", consensus_without: 0.446959, edge_without: -0.016689, erases: true }),
        book("blueharbor", { age_seconds: 300 }),
      ]),
    );
    expect(lines[0]).toEqual({
      key: "northline",
      book: "Northline",
      role: "Best price",
      age: "60 s",
      noVig: "38.6%",
      bestWithout: "Blueharbor",
      consensusWithout: "44.7%",
      edgeWithout: "−1.67%",
      note: ERASES_NOTE,
    });
    expect(lines[1].role).toBe("Consensus");
    expect(lines[1].note).toBeNull();
  });
  it("says when no comparison remains", () => {
    const [line] = stressLines(stress({}, [book("northline", { role: "best", best_book_without_key: null, consensus_without: null, edge_without: null, erases: true })]));
    expect(line.bestWithout).toBe(NO_COMPARISON);
    expect(line.consensusWithout).toBe(NO_COMPARISON);
    expect(line.edgeWithout).toBe(NO_COMPARISON);
  });
});

describe("stressFooter", () => {
  it("states the baseline of 0 and that it is not a prediction", () => {
    const text = stressFooter(stress());
    expect(text).toContain("Ages as of Mar 14,");
    expect(text).toContain("against an edge of 0, not against your minimum-edge filter");
    expect(text).toContain("It is not a prediction.");
  });
});
