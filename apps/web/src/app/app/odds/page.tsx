import type { Metadata } from "next";
import Link from "next/link";
import { AnnouncedRow } from "@/components/app/clear-mode";
import { StatusBadge } from "@/components/app/event-bits";
import { BestLabel } from "@/components/app/odds-format";
import { AutoRefresh } from "@/components/app/auto-refresh";
import { DollarAmounts, DollarCaption } from "@/components/app/dollar-amounts";
import { ExplainablePrice, Explainable, ExplainBanner, ExplainExempt, ExplainRoot, ExplainScope } from "@/components/app/explain";
import { earliestAsOf } from "@/lib/explain";
import { PageHeader } from "@/components/app/page-header";
import { EmptyState, Panel, Segmented } from "@/components/ui/primitives";
import { api, withQuery } from "@/lib/api";
import { explainMode } from "@/lib/explain-page";
import { flagOn, getFlags } from "@/lib/flags";
import { formatLine, formatPercent } from "@/lib/format";
import { getLeagues, MARKETS, pick } from "@/lib/leagues";
import type { BoardCardParts } from "@/lib/clear-mode";
import type { EventSummary, OddsComparison } from "@/lib/types";
import { QuietScreen } from "@/components/app/quiet-screen";
import { quietPaused } from "@/lib/quiet-server";

export const metadata: Metadata = { title: "Odds" };

const MAX_EVENTS = 12;

function bestLine(line: number | null | undefined, market: string): string {
  return line === null || line === undefined ? "" : ` ${formatLine(line, { signed: market === "spread" })}`;
}

/** F08: what a board card's spoken update says (Clear Mode only): each outcome's best price and book, as shown. */
function cardParts(event: EventSummary, board: OddsComparison | null, market: string): BoardCardParts {
  const names = new Map(board?.consensus.outcomes.map((o) => [o.key, o.name]) ?? []);
  return {
    kind: "board",
    event: `${event.away_team.name} at ${event.home_team.name}`,
    outcomes: (board?.best ?? []).map((best) => ({
      name: names.get(best.outcome_key) ?? best.outcome_key,
      line: bestLine(best.line, market).trim() || null,
      price: best.price,
      book: board?.books.find((b) => b.sportsbook.key === best.sportsbook_key)?.sportsbook.name ?? best.sportsbook_key,
    })),
  };
}

export default async function OddsPage({ searchParams }: { searchParams: Promise<{ league?: string; market?: string; explain?: string }> }) {
  if (await quietPaused()) return <QuietScreen />;
  const params = await searchParams;
  const mode = await explainMode("/app/odds", params);
  const leagues = await getLeagues();
  const league = pick(params.league, leagues.map((l) => l.key), leagues[0]?.key ?? "nba");
  const market = pick(params.market, MARKETS.map((m) => m.value), "moneyline");
  const events = (await api<EventSummary[]>("/v1/events", { query: { league } })).filter((event) => event.status !== "final");
  const shown = events.slice(0, MAX_EVENTS);
  const boards = await Promise.all(
    shown.map((event) =>
      api<OddsComparison>(`/v1/events/${encodeURIComponent(event.id)}/odds`, { query: { market, ...mode.query } }).catch(() => null),
    ),
  );
  const valueScreen = flagOn(await getFlags(), "value_screen");
  const href = (next: { league?: string; market?: string }) =>
    withQuery("/app/odds", { league: next.league ?? league, market: next.market ?? market });

  const asOf = earliestAsOf(boards.map((board) => board?.provenance?.as_of));

  return (
    <ExplainRoot enabled={mode.enabled} open={mode.open} base={mode.base}>
      <PageHeader
        title="Odds"
        description="The best open price for every outcome, and what the market implies once the vig is removed."
        actions={mode.explaining ? null : <AutoRefresh seconds={60} />}
      />
      {mode.explaining ? <ExplainBanner asOf={asOf} base={mode.base} /> : null}
      <div className="mb-6 space-y-1">
        <Segmented label="League" current={league} options={leagues.map((l) => ({ value: l.key, label: l.name, href: href({ league: l.key }) }))} />
        <Segmented label="Market" current={market} options={MARKETS.map((m) => ({ value: m.value, label: m.label, href: href({ market: m.value }) }))} />
      </div>

      {valueScreen ? (
        <p className="mb-4 text-sm text-muted">
          <Link href={withQuery("/app/value", { league, market })} className="inline-flex min-h-11 items-center text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink">
            Compare the best prices with the consensus of the other books
          </Link>
        </p>
      ) : null}

      <DollarCaption answer={boards} className="mb-3" />
      {shown.length === 0 ? (
        <Panel>
          <EmptyState title="No live or upcoming games in this league">Pick another league to see open markets.</EmptyState>
        </Panel>
      ) : (
        <ul className="space-y-3">
          {shown.map((event, index) => {
            const board = boards[index];
            const consensus = new Map(board?.consensus.outcomes.map((o) => [o.key, o]) ?? []);
            const open = board?.books.filter((b) => b.status === "open" && !b.is_stale).length ?? 0;
            const carrier = `odds:${event.id}:${market}`;
            return (
              <AnnouncedRow as="li" key={event.id} rowKey={`board:${event.id}:${market}`} parts={cardParts(event, board, market)}>
                <ExplainScope carrier={carrier} source={board?.provenance ? { kind: "record", provenance: board.provenance } : null}>
                <Panel as="article" className="p-4 sm:p-5">
                  <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
                    <h2 className="font-semibold">
                      <Link href={`/app/games/${event.id}?market=${market}`} className="underline decoration-line-strong underline-offset-4 hover:decoration-ink">
                        {event.away_team.name} at {event.home_team.name}
                      </Link>
                    </h2>
                    <StatusBadge event={event} />
                  </div>
                  {!board || board.best.length === 0 ? (
                    <p className="mt-3 text-sm text-muted">No book has this market open right now.</p>
                  ) : (
                    <>
                      <dl className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                        {board.best.map((best, bestIndex) => {
                          const outcome = consensus.get(best.outcome_key);
                          const book = board.books.find((b) => b.sportsbook.key === best.sportsbook_key);
                          const line = bestLine(best.line, market);
                          return (
                            <div key={best.outcome_key} className="rounded-cell bg-accent-soft px-3 py-2.5 shadow-[inset_2px_0_0_var(--ov-accent)]">
                              <dt className="truncate text-sm">
                                {outcome?.name ?? best.outcome_key}
                                {line ? (
                                  <Explainable path={`best[${bestIndex}].line`} shown={best.line} label={`${outcome?.name ?? best.outcome_key} line`} text={line.trim()} className="num">
                                    {line}
                                  </Explainable>
                                ) : null}
                              </dt>
                              <dd className="mt-1 flex items-baseline justify-between gap-3">
                                <span>
                                  <ExplainablePrice
                                    path={`best[${bestIndex}].price`}
                                    price={best.price}
                                    label={`Best price, ${outcome?.name ?? best.outcome_key}`}
                                    className="text-lg font-medium text-accent"
                                  />
                                  <span className="ml-2 text-xs text-muted">
                                    <BestLabel standardText="Best" />, {book?.sportsbook.name ?? best.sportsbook_key}
                                  </span>
                                </span>
                                {outcome ? (
                                  <span className="num text-sm text-muted" title="No-vig consensus probability">
                                    <Explainable
                                      path={`consensus.outcomes[${board.consensus.outcomes.indexOf(outcome)}].no_vig_probability`}
                                      shown={outcome.no_vig_probability}
                                      label={`No-vig consensus probability, ${outcome.name}`}
                                      text={formatPercent(outcome.no_vig_probability)}
                                    >
                                      {formatPercent(outcome.no_vig_probability)}
                                    </Explainable>{" "}
                                    no-vig
                                  </span>
                                ) : null}
                              </dd>
                              {best.dollars ? (
                                <dd>
                                  <DollarAmounts dollars={best.dollars} />
                                </dd>
                              ) : null}
                            </div>
                          );
                        })}
                      </dl>
                      <p className="mt-3 text-xs text-muted">
                        <ExplainExempt reason="count">
                          {open} of {board.books.length} books open and current.
                        </ExplainExempt>
                      </p>
                    </>
                  )}
                </Panel>
                </ExplainScope>
              </AnnouncedRow>
            );
          })}
        </ul>
      )}
      {events.length > MAX_EVENTS ? (
        <p className="mt-4 text-sm text-muted">
          <ExplainExempt reason="count">
            Showing the next {MAX_EVENTS} of {events.length} games.
          </ExplainExempt>{" "}
          <Link href={`/app/games?league=${league}`} className="underline">See all games</Link>
        </p>
      ) : null}
    </ExplainRoot>
  );
}
