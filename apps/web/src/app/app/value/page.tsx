import type { Metadata } from "next";
import Link from "next/link";
import type { Schemas } from "@oddvex/types";
import { AutoRefresh } from "@/components/app/auto-refresh";
import { AnnouncedRow } from "@/components/app/clear-mode";
import { ConsensusStress } from "@/components/app/consensus-stress";
import { StatusBadge } from "@/components/app/event-bits";
import { Freshness } from "@/components/app/freshness";
import { DollarAmounts, DollarCaption } from "@/components/app/dollar-amounts";
import { Explainable, ExplainablePrice, ExplainBanner, ExplainExempt, ExplainRoot, ExplainScope, WhyLink } from "@/components/app/explain";
import { BestLabel } from "@/components/app/odds-format";
import { earliestAsOf } from "@/lib/explain";
import { PageHeader } from "@/components/app/page-header";
import { EmptyState, Notice, Panel, PanelHeader, Segmented } from "@/components/ui/primitives";
import { api, withQuery } from "@/lib/api";
import { STRESS_FLAG } from "@/lib/consensus-stress";
import { explainMode } from "@/lib/explain-page";
import { flagOn, requireFlag } from "@/lib/flags";
import { formatLine, formatPercent, formatSignedPercent, titleCase } from "@/lib/format";
import type { ValueRowParts } from "@/lib/clear-mode";
import { getLeagues, MARKETS, pick } from "@/lib/leagues";
import { currentUser } from "@/lib/session";
import { QuietScreen } from "@/components/app/quiet-screen";
import { quietPaused } from "@/lib/quiet-server";

export const metadata: Metadata = { title: "Value" };

type ValueScreen = Schemas["ValueScreenOut"];
type Row = Schemas["ValueRowOut"];

/** Minimum edge choices, as the fraction the API takes. */
const MIN_EDGES = [
  { value: "0", label: "Any" },
  { value: "0.005", label: "0.5% or more" },
  { value: "0.01", label: "1% or more" },
  { value: "0.02", label: "2% or more" },
  { value: "0.05", label: "5% or more" },
] as const;

function lineText(row: Row): string {
  if (row.line === null || row.line === undefined) return "";
  return formatLine(row.line, { signed: row.market === "spread" });
}

function gameHref(row: Row): string {
  return `/app/games/${encodeURIComponent(row.event.id)}?market=${encodeURIComponent(row.market)}`;
}

function gameName(row: Row): string {
  return `${row.event.away_team.name} at ${row.event.home_team.name}`;
}

function ConsensusLabel({ row }: { row: Row }) {
  return (
    <>
      Consensus of{" "}
      <Explainable path="books_in_consensus" shown={row.books_in_consensus} label="Books in the consensus" text={String(row.books_in_consensus)}>
        {row.books_in_consensus}
      </Explainable>{" "}
      other {row.books_in_consensus === 1 ? "book" : "books"}
    </>
  );
}

/** The stable id of one value row; the card (phones) and the table row are separate figures. */
function rowCarrier(row: Row, view: "card" | "table"): string {
  const line = row.line === null || row.line === undefined ? "" : `:${row.line}`;
  return `${view === "card" ? "value-card" : "value"}:${row.event.id}:${row.market}:${row.outcome_key}${line}`;
}

function RowLine({ row }: { row: Row }) {
  const text = lineText(row);
  if (!text) return null;
  return (
    <Explainable path="line" shown={row.line} label={`${row.outcome_name} line`} text={text} className="num">
      {text}
    </Explainable>
  );
}

function Percent({ row, field, label, signed }: { row: Row; field: "edge" | "consensus_probability" | "breakeven_probability"; label: string; signed?: boolean }) {
  const value = row[field];
  const text = signed ? formatSignedPercent(value, 2) : formatPercent(value);
  return (
    <Explainable path={field} shown={value} label={label} text={text}>
      {text}
    </Explainable>
  );
}

function rowId(row: Row): string {
  return `${row.event.id}-${row.market}-${row.outcome_key}-${row.line ?? ""}`;
}

/** F08: what a value row's spoken update says (Clear Mode only): the fields the row shows. */
function valueParts(row: Row): ValueRowParts {
  return {
    kind: "value",
    event: gameName(row),
    outcome: row.outcome_name,
    line: lineText(row) || null,
    book: row.sportsbook.name,
    price: row.best_price,
    edge: row.edge,
  };
}

function TrackLink({ row }: { row: Row }) {
  return (
    <Link href={`${gameHref(row)}#quickbet-heading`} className="inline-flex min-h-11 items-center text-sm font-medium underline decoration-line-strong underline-offset-4 hover:decoration-ink">
      Track this
      <span className="sr-only">
        : {row.outcome_name} {lineText(row)}, {gameName(row)}
      </span>
    </Link>
  );
}

export default async function ValuePage({ searchParams }: { searchParams: Promise<{ league?: string; market?: string; min_edge?: string; explain?: string }> }) {
  if (await quietPaused()) return <QuietScreen />;
  const flags = await requireFlag("value_screen");
  const params = await searchParams;
  const mode = await explainMode("/app/value", params);
  const [leagues, user] = await Promise.all([getLeagues(), currentUser()]);
  const league = pick(params.league, ["all", ...leagues.map((l) => l.key)], "all");
  const market = pick(params.market, ["all", ...MARKETS.map((m) => m.value)], "all");
  const minEdge = pick(params.min_edge, MIN_EDGES.map((m) => m.value), "0");
  const screen = await api<ValueScreen>("/v1/value", {
    query: {
      league: league === "all" ? undefined : league,
      market: market === "all" ? undefined : market,
      min_edge: minEdge,
      stress: flagOn(flags, STRESS_FLAG) ? "true" : undefined,
      ...mode.query,
    },
  });
  const { rows } = screen;

  const href = (next: { league?: string; market?: string; min_edge?: string }) => {
    const merged = { league, market, min_edge: minEdge, ...next };
    return withQuery("/app/value", {
      league: merged.league === "all" ? undefined : merged.league,
      market: merged.market === "all" ? undefined : merged.market,
      min_edge: merged.min_edge === "0" ? undefined : merged.min_edge,
    });
  };
  const filtered = league !== "all" || market !== "all" || minEdge !== "0";

  const source = (row: Row) => (row.provenance ? ({ kind: "record", provenance: row.provenance } as const) : null);

  return (
    <ExplainRoot enabled={mode.enabled} open={mode.open} base={mode.base}>
      <PageHeader
        title="Value"
        description="Where one sportsbook's price is longer than the other books' no-vig consensus. A comparison of prices, not a prediction."
        actions={mode.explaining ? null : <AutoRefresh seconds={60} />}
      />
      {mode.explaining ? <ExplainBanner asOf={earliestAsOf(rows.map((row) => row.provenance?.as_of))} base={mode.base} /> : null}

      <div className="mb-5 space-y-3">
        <Notice tone="warn" title="Read this first">
          {screen.caveat}
          {screen.data_mode === "synthetic" ? " This preview runs on synthetic data: every book is the same model plus a margin and noise, so no row here reflects a real edge." : null}
          {screen.data_mode === "replay" ? " This preview replays past games: every book is simulated around one recorded closing line, so no row here reflects a real edge." : null}
        </Notice>
        <Notice tone="second" title="How it is calculated">
          <ExplainExempt reason="echo">{screen.method}</ExplainExempt> <Link href="/methodology#edge-vs-consensus">Formula and a worked example</Link>
          {flagOn(flags, "open_scorecards") ? (
            <>
              {" "}
              <Link href="/app/scorecards">How past value flags compared with the closing line</Link>
            </>
          ) : null}
        </Notice>
      </div>

      <div className="mb-6 space-y-1">
        <Segmented
          label="League"
          current={league}
          options={[{ value: "all", label: "All leagues", href: href({ league: "all" }) }, ...leagues.map((l) => ({ value: l.key, label: l.name, href: href({ league: l.key }) }))]}
        />
        <Segmented
          label="Market"
          current={market}
          options={[{ value: "all", label: "All markets", href: href({ market: "all" }) }, ...MARKETS.map((m) => ({ value: m.value, label: m.label, href: href({ market: m.value }) }))]}
        />
        <Segmented label="Minimum edge" current={minEdge} options={MIN_EDGES.map((m) => ({ value: m.value, label: m.value === "0" ? "Any edge" : m.label, href: href({ min_edge: m.value }) }))} />
      </div>

      <DollarCaption answer={rows} className="mb-3" />
      <Panel aria-labelledby="value-heading">
        <PanelHeader
          id="value-heading"
          title="Prices above the consensus"
          description={<ExplainExempt reason="count">{`${rows.length} ${rows.length === 1 ? "outcome" : "outcomes"}, largest edge first`}</ExplainExempt>}
          action={<Freshness at={screen.as_of} prefix="Checked" />}
        />
        {rows.length === 0 ? (
          <EmptyState title="Nothing qualifies right now" action={filtered ? <Link href="/app/value" className="inline-flex min-h-11 items-center underline underline-offset-4">Clear filters</Link> : undefined}>
            On many slates no price sits above the consensus of the other books, and that is normal. Prices move, so
            the list changes through the day.{filtered ? " A lower minimum edge or another league may show more." : ""}
          </EmptyState>
        ) : (
          <>
            {/* Phones: one card per outcome. */}
            <ul className="divide-y divide-line md:hidden">
              {rows.map((row, index) => (
                <AnnouncedRow as="li" key={rowId(row)} rowKey={`value-card:${rowId(row)}`} parts={valueParts(row)} className="space-y-3 px-4 py-4">
                  <ExplainScope carrier={rowCarrier(row, "card")} source={source(row)}>
                  <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                    <Link href={gameHref(row)} className="font-medium underline decoration-line-strong underline-offset-4 hover:decoration-ink">
                      {gameName(row)}
                    </Link>
                    <StatusBadge event={row.event} />
                  </div>
                  <p>
                    {row.outcome_name} <RowLine row={row} />
                    <span className="text-sm text-muted">, {titleCase(row.market).toLowerCase()}</span>
                  </p>
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
                    <div>
                      <dt className="text-xs text-muted">
                        <BestLabel standardText="Best price" />
                      </dt>
                      <dd>
                        <ExplainablePrice path="best_price" price={row.best_price} label={`Best price, ${row.outcome_name}`} className="font-medium" />{" "}
                        <span className="text-muted">at {row.sportsbook.name}</span>
                        <DollarAmounts dollars={row.best_price_dollars} />
                      </dd>
                      {row.last_updated ? (
                        <dd>
                          <Freshness at={row.last_updated} />
                        </dd>
                      ) : null}
                    </div>
                    <div>
                      <dt className="text-xs text-muted">Edge vs consensus</dt>
                      <dd className="num font-medium">
                        <Percent row={row} field="edge" label="Edge vs consensus" signed />
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted">
                        <ConsensusLabel row={row} />
                      </dt>
                      <dd className="num">
                        <Percent row={row} field="consensus_probability" label="Consensus probability" />
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-muted">Break-even at the best price</dt>
                      <dd className="num">
                        <Percent row={row} field="breakeven_probability" label="Break-even at the best price" />
                      </dd>
                    </div>
                  </dl>
                  <ConsensusStress row={row} idPrefix={`stress-card-${index}`} />
                  {user ? <TrackLink row={row} /> : null}
                  <WhyLink ruleKey="value.row" />
                  </ExplainScope>
                </AnnouncedRow>
              ))}
            </ul>

            {/*
              From tablet width: a table. Relative, so the table's absolutely positioned screen-reader text (the Actions
              header) is clipped by this box instead of widening the page when the table scrolls sideways.
            */}
            <div className="relative hidden overflow-x-auto md:block" tabIndex={0} role="region" aria-label="Table, scrolls sideways">
              <table className="w-full min-w-[52rem] border-collapse text-sm">
                <caption className="sr-only">Outcomes where the best price is above the no-vig consensus of the other sportsbooks</caption>
                <thead>
                  <tr className="text-left text-xs text-muted">
                    <th scope="col" className="px-5 py-2.5 font-medium">Game</th>
                    <th scope="col" className="px-2 py-2.5 font-medium">Outcome</th>
                    <th scope="col" className="px-2 py-2.5 font-medium">Best price</th>
                    <th scope="col" className="px-2 py-2.5 text-right font-medium">Consensus of other books</th>
                    <th scope="col" className="px-2 py-2.5 text-right font-medium">Break-even at the best price</th>
                    <th scope="col" className="px-2 py-2.5 text-right font-medium">Edge vs consensus</th>
                    {user ? <th scope="col" className="px-5 py-2.5 font-medium"><span className="sr-only">Actions</span></th> : null}
                  </tr>
                </thead>
                {/* One body per outcome: its row, then its stress test in a full-width row of its own (F09). */}
                {rows.map((row, index) => (
                  <tbody key={rowId(row)}>
                    <AnnouncedRow as="tr" rowKey={`value-table:${rowId(row)}`} parts={valueParts(row)} className="border-t border-line align-top">
                      <ExplainScope carrier={rowCarrier(row, "table")} source={source(row)}>
                      <th scope="row" className="px-5 py-3 text-left font-medium">
                        <Link href={gameHref(row)} className="underline decoration-line-strong underline-offset-4 hover:decoration-ink">
                          {gameName(row)}
                        </Link>
                        <span className="mt-1 block font-normal">
                          <StatusBadge event={row.event} />
                        </span>
                        <WhyLink ruleKey="value.row" />
                      </th>
                      <td className="px-2 py-3">
                        {row.outcome_name} <RowLine row={row} />
                        <span className="block text-xs text-muted">{titleCase(row.market)}</span>
                      </td>
                      <td className="px-2 py-3">
                        <ExplainablePrice path="best_price" price={row.best_price} label={`Best price, ${row.outcome_name}`} className="font-medium" />{" "}
                        <span className="text-muted">at {row.sportsbook.name}</span>
                        <DollarAmounts dollars={row.best_price_dollars} />
                        <BestLabel standardText={null} className="mt-1 flex text-xs" />
                        {row.last_updated ? <Freshness at={row.last_updated} className="mt-1 flex" /> : null}
                      </td>
                      <td className="px-2 py-3 text-right">
                        <span className="num">
                          <Percent row={row} field="consensus_probability" label="Consensus probability" />
                        </span>
                        <span className="block text-xs text-muted">
                          <ConsensusLabel row={row} />
                        </span>
                      </td>
                      <td className="num px-2 py-3 text-right">
                        <Percent row={row} field="breakeven_probability" label="Break-even at the best price" />
                      </td>
                      <td className="num px-2 py-3 text-right font-medium">
                        <Percent row={row} field="edge" label="Edge vs consensus" signed />
                      </td>
                      {user ? (
                        <td className="whitespace-nowrap px-5 py-1 text-right">
                          <TrackLink row={row} />
                        </td>
                      ) : null}
                      </ExplainScope>
                    </AnnouncedRow>
                    {row.stress ? (
                      <tr>
                        <td colSpan={user ? 7 : 6} className="px-5 pb-3">
                          <ConsensusStress row={row} idPrefix={`stress-table-${index}`} />
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                ))}
              </table>
            </div>
            <p className="border-t border-line px-4 py-2.5 text-xs text-muted sm:px-5" data-explain-exempt="echo">
              Edge vs consensus is the expected return per $1 staked at the best price, if the consensus probability were the true one. It often is not.
              {user ? " Track this opens the game, where you can record a bet you placed elsewhere. OddVex does not place bets." : ""}
            </p>
          </>
        )}
      </Panel>
    </ExplainRoot>
  );
}
