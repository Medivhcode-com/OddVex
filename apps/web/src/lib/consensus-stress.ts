import type { Schemas } from "@oddvex/types";
import { formatDateTime, formatPercent, formatSignedPercent } from "@/lib/format";

/** The flag of the consensus stress test (F09). While it is off the value screen asks exactly what it asked before. */
export const STRESS_FLAG = "consensus_stress";

type Row = Pick<Schemas["ValueRowOut"], "books_in_consensus" | "stress">;
type Stress = Schemas["ConsensusStressOut"];

export const NO_COMPARISON = "No comparison left";
export const ERASES_NOTE = "Best price no longer beats the consensus";
export const STRESS_COLUMNS = [
  "Book",
  "Role",
  "Quote age",
  "No-vig probability",
  "Best price without it",
  "Consensus without it",
  "Edge without it",
] as const;

/**
 * The verdict of a row's stress test, in words. It follows only the API's booleans, `coverage_min_books`,
 * `books_in_consensus` and the number of books: no threshold is held here. `null` when the row has none.
 */
export function stressSummary(row: Row): string | null {
  const stress = row.stress;
  if (!stress) return null;
  if (stress.thin_coverage && stress.one_book_erases) {
    return "Fragile: few books, and without one book the best price no longer beats the consensus";
  }
  if (stress.one_book_erases) return "Fragile: without one book, the best price no longer beats the consensus";
  if (stress.thin_coverage) {
    return `Fragile: ${row.books_in_consensus} books in the consensus, fewer than ${stress.coverage_min_books}`;
  }
  if (stress.fragile) return "Fragile";
  return `The best price still beats the consensus with any one of these ${stress.books.length} books removed`;
}

export type StressLine = {
  key: string;
  book: string;
  role: string;
  age: string;
  noVig: string;
  bestWithout: string;
  consensusWithout: string;
  edgeWithout: string;
  /** Set on a line whose removal erases the comparison. */
  note: string | null;
};

/** One line per book, as the API gives it: no arithmetic, only formatting. */
export function stressLines(stress: Stress): StressLine[] {
  const names = new Map(stress.books.map((book) => [book.sportsbook.key, book.sportsbook.name]));
  return stress.books.map((book) => ({
    key: book.sportsbook.key,
    book: book.sportsbook.name,
    role: book.role === "best" ? "Best price" : "Consensus",
    age: `${book.age_seconds} s`,
    noVig: formatPercent(book.no_vig_probability),
    bestWithout: book.best_book_without_key === null ? NO_COMPARISON : (names.get(book.best_book_without_key) ?? book.best_book_without_key),
    consensusWithout: book.consensus_without === null ? NO_COMPARISON : formatPercent(book.consensus_without),
    edgeWithout: book.edge_without === null ? NO_COMPARISON : formatSignedPercent(book.edge_without, 2),
    note: book.erases ? ERASES_NOTE : null,
  }));
}

/** The sentence under the table. */
export function stressFooter(stress: Stress): string {
  return (
    `Ages as of ${formatDateTime(stress.as_of)}. Each line recomputes the comparison without one book and checks it ` +
    "against an edge of 0, not against your minimum-edge filter. This shows how much the comparison leans on single " +
    "books. It is not a prediction."
  );
}
