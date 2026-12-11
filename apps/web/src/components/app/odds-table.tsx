import clsx from "clsx";
import { AnnouncedRow } from "@/components/app/clear-mode";
import { Freshness, UndatedFreshness } from "@/components/app/freshness";
import { DollarAmounts, DollarBasis } from "@/components/app/dollar-amounts";
import { Explainable, ExplainablePrice, ExplainablePriceNote, ExplainExempt } from "@/components/app/explain";
import { formatLine, formatPercent } from "@/lib/format";
import type { BookRowParts } from "@/lib/clear-mode";
import type { BookRow, OddsComparison, Outcome } from "@/lib/types";

function lineText(market: string, outcome: Outcome) {
  if (outcome.line === null || outcome.line === undefined) return null;
  if (market === "spread") return formatLine(outcome.line, { signed: true });
  return `${outcome.key.startsWith("over") ? "O" : outcome.key.startsWith("under") ? "U" : ""} ${formatLine(outcome.line)}`.trim();
}

/** F08: what a book row's spoken update says (Clear Mode only): the same fields the row shows. */
function bookParts(odds: OddsComparison, book: BookRow, columns: { key: string; name: string }[]): BookRowParts {
  const outcomes: BookRowParts["outcomes"] = [];
  for (const column of columns) {
    const outcome = book.outcomes.find((o) => o.key === column.key);
    if (outcome) outcomes.push({ name: column.name, line: lineText(odds.market, outcome), price: outcome.price, best: outcome.is_best });
  }
  return { kind: "book", book: book.sportsbook.name, status: book.status, stale: book.is_stale, outcomes };
}

/**
 * Books as rows, outcomes as columns. On a phone the table scrolls sideways with the book column pinned.
 * Best price = mint notch + the word "Best". Stale and closed markets are spelled out. The stale
 * label follows the API's `is_stale`, which also covers a quote with no time and, for a game in
 * progress, a quote last updated before the latest score change.
 */
export function OddsTable({ odds }: { odds: OddsComparison }) {
  const columns = odds.consensus.outcomes.length
    ? odds.consensus.outcomes.map((o) => ({ key: o.key, name: o.name }))
    : (odds.books.find((b) => b.outcomes.length)?.outcomes.map((o) => ({ key: o.key, name: o.name })) ?? []);
  const holds = new Map(odds.holds.map((h, index) => [h.sportsbook_key, { hold: h.hold, index }]));
  const open = odds.books.filter((b) => b.status === "open");

  if (columns.length === 0) {
    return <p className="px-5 py-10 text-center text-muted">No sportsbook is offering this market right now.</p>;
  }

  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Table, scrolls sideways">
      <table className="w-full min-w-[34rem] border-collapse text-sm">
        <caption className="sr-only">
          {odds.market} prices by sportsbook. <ExplainExempt reason="count">{open.length} of {odds.books.length} books are open.</ExplainExempt>
        </caption>
        <thead>
          <tr className="text-xs text-muted">
            <th scope="col" className="sticky left-0 z-10 bg-surface px-4 py-2.5 text-left font-medium sm:px-5">
              Sportsbook
            </th>
            {columns.map((column) => (
              <th key={column.key} scope="col" className="px-2 py-2.5 text-right font-medium">
                {column.name}
              </th>
            ))}
            <th scope="col" className="px-4 py-2.5 text-right font-medium sm:px-5">
              Hold
            </th>
          </tr>
        </thead>
        <tbody>
          {odds.books.map((book, bookIndex) => {
            const hold = holds.get(book.sportsbook.key);
            return (
              <AnnouncedRow
                as="tr"
                key={book.sportsbook.key}
                rowKey={`odds:${odds.event.id}:${odds.market}:${book.sportsbook.key}`}
                parts={bookParts(odds, book, columns)}
                focusable
                clearProps={{ "data-stale": book.status === "open" && book.is_stale ? "" : undefined }}
                className="border-t border-line"
              >
                <th scope="row" className="sticky left-0 z-10 bg-surface px-4 py-3 text-left font-medium sm:px-5">
                  {book.sportsbook.name}
                  <span className="mt-0.5 block font-normal">
                    {book.status !== "open" ? (
                      <span className="text-xs capitalize text-muted">{book.status}</span>
                    ) : book.last_updated ? (
                      <Freshness at={book.last_updated} stale={book.is_stale} prefix="" />
                    ) : (
                      <UndatedFreshness stale={book.is_stale} />
                    )}
                  </span>
                </th>
                {book.status !== "open" ? (
                  <td colSpan={columns.length} className="px-2 py-3 text-center text-xs text-muted">
                    {book.status === "suspended" ? "Market suspended by this book" : "Not offered by this book"}
                  </td>
                ) : (
                  columns.map((column) => {
                    const outcomeIndex = book.outcomes.findIndex((o) => o.key === column.key);
                    const outcome = outcomeIndex < 0 ? undefined : book.outcomes[outcomeIndex];
                    if (!outcome) {
                      return (
                        <td key={column.key} className="px-2 py-3 text-right text-xs text-muted">
                          Not offered
                        </td>
                      );
                    }
                    const line = lineText(odds.market, outcome);
                    const at = `books[${bookIndex}].outcomes[${outcomeIndex}]`;
                    const name = `${book.sportsbook.name}, ${outcome.name}`;
                    return (
                      <td key={column.key} className="px-2 py-2 text-right">
                        <span
                          className={clsx(
                            "inline-flex min-w-[4.5rem] flex-col items-end rounded-cell px-2 py-1",
                            outcome.is_best && "bg-accent-soft text-accent shadow-[inset_2px_0_0_var(--ov-accent)]",
                            book.is_stale && "text-muted",
                          )}
                        >
                          <span className="flex items-baseline gap-1.5">
                            {line ? (
                              <Explainable path={`${at}.line`} shown={outcome.line} label={`${name} line`} text={line} className="num text-xs">
                                {line}
                              </Explainable>
                            ) : null}
                            <ExplainablePrice path={`${at}.price`} price={outcome.price} label={`${name} price`} className="font-medium" />
                          </span>
                          <span className="text-[0.6875rem] leading-4">
                            <ExplainablePriceNote path={`${at}.price`} price={outcome.price} best={outcome.is_best} label={`${name} implied probability`} />
                          </span>
                          <DollarAmounts dollars={outcome.dollars} showBasis={false} className="text-right" />
                        </span>
                      </td>
                    );
                  })
                )}
                <td className="num px-4 py-3 text-right text-muted sm:px-5">
                  {hold === undefined ? (
                    ""
                  ) : (
                    <Explainable path={`holds[${hold.index}].hold`} shown={hold.hold} label={`${book.sportsbook.name} hold`} text={formatPercent(hold.hold)}>
                      {formatPercent(hold.hold)}
                    </Explainable>
                  )}
                </td>
              </AnnouncedRow>
            );
          })}
        </tbody>
        {odds.consensus.outcomes.length ? (
          <tfoot>
            <tr className="border-t border-line-strong">
              <th scope="row" className="sticky left-0 z-10 bg-surface px-4 py-3 text-left font-medium sm:px-5">
                No-vig consensus
                <span className="block text-xs font-normal text-muted">
                  <Explainable path="consensus.books_used" shown={odds.consensus.books_used} label="Books in the consensus" text={String(odds.consensus.books_used)}>
                    {odds.consensus.books_used}
                  </Explainable>{" "}
                  {odds.consensus.books_used === 1 ? "book" : "books"}
                </span>
                <DollarBasis dollars={odds.consensus.outcomes[0]?.fair_dollars} className="font-normal" />
              </th>
              {odds.consensus.outcomes.map((outcome, index) => (
                <td key={outcome.key} className="num px-2 py-3 pr-4 text-right font-medium">
                  <Explainable
                    path={`consensus.outcomes[${index}].no_vig_probability`}
                    shown={outcome.no_vig_probability}
                    label={`No-vig consensus probability, ${outcome.name}`}
                    text={formatPercent(outcome.no_vig_probability)}
                  >
                    {formatPercent(outcome.no_vig_probability)}
                  </Explainable>
                  <DollarAmounts dollars={outcome.fair_dollars} fairPrice showBasis={false} className="font-normal" />
                </td>
              ))}
              <td />
            </tr>
          </tfoot>
        ) : null}
      </table>
    </div>
  );
}
