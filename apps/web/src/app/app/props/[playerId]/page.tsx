import type { Metadata } from "next";
import Link from "next/link";
import { notFound, unstable_rethrow } from "next/navigation";
import { Suspense } from "react";
import clsx from "clsx";
import { Freshness } from "@/components/app/freshness";
import { RememberResearch } from "@/components/app/remember-research";
import { WatchButton } from "@/components/app/watch-button";
import { TrendStressPanel } from "@/components/app/trend-stress";
import { analyzerQuery } from "@/lib/trend-stress";
import { currentUser } from "@/lib/session";
import { getWatchlist, watchId } from "@/lib/watchlist";
import { DollarAmounts, DollarBasis, DollarCaption } from "@/components/app/dollar-amounts";
import { Explainable, ExplainablePrice, ExplainablePriceNote, ExplainBanner, ExplainExempt, ExplainRoot, ExplainScope } from "@/components/app/explain";
import { explainMode } from "@/lib/explain-page";
import { valuesAt } from "@/lib/explain";
import { GameLogBars } from "@/components/ui/charts";
import { Notice, Panel, PanelHeader, Segmented, Stat } from "@/components/ui/primitives";
import { apiOrNull, withQuery } from "@/lib/api";
import { flagOn, getFlags } from "@/lib/flags";
import { formatDay, formatLine, formatPercent, titleCase } from "@/lib/format";
import { pick } from "@/lib/leagues";
import type { Dollars } from "@/lib/dollar-view";
import type { PriceT, PropAnalysis } from "@/lib/types";
import { QuietScreen } from "@/components/app/quiet-screen";
import { QUIET_METADATA, quietPaused } from "@/lib/quiet-server";

type Props = { params: Promise<{ playerId: string }>; searchParams: Promise<{ market?: string; window?: string; split?: string; explain?: string }> };

const WINDOWS = ["5", "10", "20", "season"] as const;
const SPLITS = ["all", "home", "away", "vs_opponent"] as const;
const SPLIT_LABEL = { all: "All games", home: "Home", away: "Away", vs_opponent: "Vs opponent" };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  if (await quietPaused()) return QUIET_METADATA;
  const data = await apiOrNull<PropAnalysis>(`/v1/players/${encodeURIComponent((await params).playerId)}/props`).catch(() => null);
  return { title: data ? `${data.player.name} props` : "Player props" };
}

function avg(value: number | null | undefined) {
  return value === null || value === undefined ? "n/a" : value.toFixed(1);
}

function Avg({ path, value, label }: { path: string; value: number | null | undefined; label: string }) {
  if (value === null || value === undefined) return <>n/a</>;
  return (
    <Explainable path={path} shown={value} label={label} text={avg(value)}>
      {avg(value)}
    </Explainable>
  );
}

function Count({ path, value, label }: { path: string; value: number; label: string }) {
  return (
    <Explainable path={path} shown={value} label={label} text={String(value)}>
      {value}
    </Explainable>
  );
}

function PriceCell({ price, best, path, label, dollars }: { price?: PriceT | null; best: boolean; path: string; label: string; dollars?: Dollars | null }) {
  if (!price) return <span className="text-xs text-muted">Not offered</span>;
  return (
    <span className={clsx("inline-flex min-w-16 flex-col items-end rounded-cell px-2 py-1", best && "bg-accent-soft text-accent shadow-[inset_2px_0_0_var(--ov-accent)]")}>
      <ExplainablePrice path={path} price={price} label={label} className="font-medium" />
      <span className="text-[0.6875rem] leading-4"><ExplainablePriceNote path={path} price={price} best={best} label={`${label}, implied probability`} /></span>
      <DollarAmounts dollars={dollars} showBasis={false} className="text-right" />
    </span>
  );
}

export default async function PropAnalyzerPage({ params, searchParams }: Props) {
  if (await quietPaused()) return <QuietScreen />;
  const playerId = encodeURIComponent((await params).playerId);
  const query = await searchParams;
  const mode = await explainMode(`/app/props/${playerId}`, query);
  const window = pick(query.window, WINDOWS, "10");
  const split = pick(query.split, SPLITS, "all");
  const flags = await getFlags();
  const data = await apiOrNull<PropAnalysis>(`/v1/players/${playerId}/props`, {
    query: { ...analyzerQuery({ market: query.market, window, split }, flags), ...mode.query },
  });
  if (!data) notFound();
  // The page still renders when the account cannot be read; a redirect that ends a dead session must get through.
  const user = await currentUser().catch((error) => {
    unstable_rethrow(error);
    return null;
  });
  const watchlist = await getWatchlist(Boolean(user));
  // Today (F04) remembers the player last opened on this browser, only while its flag is on.
  const remember = user !== null && flagOn(await getFlags(), "today");
  const market = data.market;
  const href = (next: { market?: string; window?: string; split?: string }) =>
    withQuery(`/app/props/${playerId}`, { market: next.market ?? market, window: next.window ?? window, split: next.split ?? split });
  const line = data.consensus_line;
  const { hit_rate: hit } = data;
  const log = [...data.game_log].sort((a, b) => a.date.localeCompare(b.date));
  const chartGames = log.slice(-20);

  const carrier = `playerprops:${data.player.id}:${market}`;
  const fmtRate = (value: number | null | undefined) => formatPercent(value, 0);

  return (
    <>
      {/* Today (F04) remembers this page once it hydrates. Kept out of the Suspense boundary so it hydrates
          with the shell and does not wait for every Tap to Explain (F07) figure below it. */}
      {remember && user ? <RememberResearch userId={user.id} research={`player:${data.player.id}`} /> : null}
      <Suspense>
    <ExplainRoot enabled={mode.enabled} open={mode.open} base={mode.base}>
      <ExplainScope carrier={carrier} source={data.provenance ? { kind: "record", provenance: data.provenance } : null}>
      {mode.explaining ? <ExplainBanner asOf={data.provenance?.as_of ?? null} base={mode.base} /> : null}
      <Link href={`/app/props?league=${data.player.league}`} className="text-sm text-muted underline underline-offset-4 hover:text-ink">
        All props
      </Link>
      <div className="mb-5 mt-3">
        <h1 className="text-2xl font-semibold tracking-tight">{data.player.name}</h1>
        <p className="mt-1 text-muted">
          {data.player.team.name}
          {data.player.position ? `, ${data.player.position}` : ""}
          {data.opponent ? `. Next: ${data.opponent.name}` : ""}
          {data.next_event ? (
            <>
              , <time dateTime={data.next_event.start_time}>{formatDay(data.next_event.start_time)}</time>
            </>
          ) : null}
        </p>
        <div className="mt-3">
          <WatchButton kind="player" refId={data.player.id} name={data.player.name} itemId={watchId(watchlist, "player", data.player.id)} signedIn={Boolean(user)} returnTo={`/app/props/${playerId}`} />
        </div>
      </div>

      <div className="mb-5 space-y-1">
        <Segmented label="Stat" current={market} options={data.available_markets.map((m) => ({ value: m, label: titleCase(m), href: href({ market: m }) }))} />
        <Segmented label="Games" current={window} options={WINDOWS.map((w) => ({ value: w, label: w === "season" ? "Season" : `Last ${w}`, href: href({ window: w }) }))} />
        <Segmented label="Split" current={split} options={SPLITS.map((s) => ({ value: s, label: SPLIT_LABEL[s], href: href({ split: s }) }))} />
      </div>

      <div className="space-y-5">
        <Panel aria-labelledby="hit-heading">
          <PanelHeader
            id="hit-heading"
            title={`${titleCase(market)} against the line`}
            description={
              line === null || line === undefined ? (
                "No line is posted, so there is nothing to measure against."
              ) : (
                <>
                  Consensus line{" "}
                  <Explainable path="consensus_line" shown={line} label="Consensus line" text={formatLine(line)}>
                    {formatLine(line)}
                  </Explainable>
                </>
              )
            }
          />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-5 border-b border-line p-4 sm:p-5 md:grid-cols-4">
            <Stat
              label="Over rate"
              value={
                hit.rate === null || hit.rate === undefined ? (
                  fmtRate(hit.rate)
                ) : (
                  <Explainable path="hit_rate.rate" shown={hit.rate} label="Over rate" text={fmtRate(hit.rate)}>
                    {fmtRate(hit.rate)}
                  </Explainable>
                )
              }
              hint={
                <>
                  <Count path="hit_rate.over_count" value={hit.over_count} label="Games over the line" /> of{" "}
                  <Count path="hit_rate.sample_size" value={hit.sample_size} label="Games counted" /> games
                  {hit.pushes ? (
                    <>
                      , <Count path="hit_rate.pushes" value={hit.pushes} label="Pushes" /> push{hit.pushes > 1 ? "es" : ""} excluded
                    </>
                  ) : null}
                </>
              }
            />
            <Stat
              label={<ExplainExempt reason="echo">95% range</ExplainExempt>}
              value={
                hit.ci_low === null || hit.ci_low === undefined || hit.ci_high === null || hit.ci_high === undefined ? (
                  "n/a"
                ) : (
                  <>
                    <Explainable path="hit_rate.ci_low" shown={hit.ci_low} label="Range, low end" text={fmtRate(hit.ci_low)}>
                      {fmtRate(hit.ci_low)}
                    </Explainable>{" "}
                    to{" "}
                    <Explainable path="hit_rate.ci_high" shown={hit.ci_high} label="Range, high end" text={fmtRate(hit.ci_high)}>
                      {fmtRate(hit.ci_high)}
                    </Explainable>
                  </>
                )
              }
              hint="Wilson interval. Wider means less evidence."
            />
            <Stat label="Average, this view" value={<Avg path="averages.window" value={data.averages.window} label="Average, this view" />} />
            <Stat
              label="Season average"
              value={<Avg path="averages.season" value={data.averages.season} label="Season average" />}
              hint={
                <>
                  Home <Avg path="averages.home" value={data.averages.home} label="Home average" />, away{" "}
                  <Avg path="averages.away" value={data.averages.away} label="Away average" />
                </>
              }
            />
          </dl>
          <div className="p-3 sm:p-5">
            {line === null || line === undefined ? (
              <p className="py-6 text-center text-sm text-muted">The game log will chart here once a line is posted.</p>
            ) : (
              <GameLogBars
                line={line}
                summary={`${data.player.name} ${titleCase(market)}: over ${formatLine(line)} in ${hit.over_count} of ${hit.sample_size} games shown`}
                games={chartGames.map((game) => ({
                  label: `${game.is_home ? "v" : "@"}${game.opponent.abbreviation}`,
                  value: game.value,
                  detail: `${formatDay(game.date)} ${game.is_home ? "vs" : "at"} ${game.opponent.name}: ${game.value} (${game.result})`,
                }))}
              />
            )}
            {mode.enabled && data.game_log.length ? (
              <p className="mt-2 text-xs">
                <Explainable path="game_log[*].value" shown={valuesAt(data, "game_log[*].value")} label={`${data.player.name} game log`} text="">
                  Explain these bars
                </Explainable>
              </p>
            ) : null}
          </div>
          <div className="border-t border-line p-4 sm:p-5">
            <Notice title="A record, not a forecast">{data.caveat}</Notice>
          </div>
          {data.trend_stress ? (
            <div className="border-t border-line p-4 sm:p-5">
              <TrendStressPanel stress={data.trend_stress} />
            </div>
          ) : null}
        </Panel>

        <Panel aria-labelledby="offers-heading">
          <PanelHeader id="offers-heading" title="Lines and prices by book" description="Books can post different lines. Best is marked among books at the consensus line." />
          <DollarCaption answer={data.offers} className="px-4 pt-3 sm:px-5" />
          <DollarBasis dollars={data.offers.map((o) => o.over_dollars ?? o.under_dollars).find((d) => d?.fair_basis)} className="px-4 sm:px-5" />
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Table, scrolls sideways">
            <table className="w-full min-w-[30rem] border-collapse text-sm">
              <caption className="sr-only">Prop offers by sportsbook</caption>
              <thead>
                <tr className="text-xs text-muted">
                  <th scope="col" className="px-4 py-2.5 text-left font-medium sm:px-5">Sportsbook</th>
                  <th scope="col" className="px-2 py-2.5 text-right font-medium">Line</th>
                  <th scope="col" className="px-2 py-2.5 text-right font-medium">Over</th>
                  <th scope="col" className="px-4 py-2.5 text-right font-medium sm:px-5">Under</th>
                </tr>
              </thead>
              <tbody>
                {data.offers.map((offer, index) => (
                  <tr key={offer.sportsbook.key} className="border-t border-line">
                    <th scope="row" className="px-4 py-3 text-left font-medium sm:px-5">
                      {offer.sportsbook.name}
                      <span className="mt-0.5 block font-normal">
                        {offer.status === "open" && offer.last_updated ? (
                          <Freshness at={offer.last_updated} stale={offer.is_stale} prefix="" />
                        ) : (
                          <span className="text-xs capitalize text-muted">{offer.status}</span>
                        )}
                      </span>
                    </th>
                    {offer.status !== "open" ? (
                      <td colSpan={3} className="px-4 py-3 text-center text-xs text-muted">
                        {offer.status === "suspended" ? "Market suspended by this book" : "Not offered by this book"}
                      </td>
                    ) : (
                      <>
                        <td className="num px-2 py-3 text-right font-medium">
                          <Explainable path={`offers[${index}].line`} shown={offer.line} label={`${offer.sportsbook.name} line`} text={formatLine(offer.line)}>
                            {formatLine(offer.line)}
                          </Explainable>
                        </td>
                        <td className={clsx("px-2 py-2 text-right", offer.is_stale && "text-muted")}>
                          <PriceCell price={offer.over} best={offer.is_best_over} path={`offers[${index}].over`} label={`${offer.sportsbook.name} over`} dollars={offer.over_dollars} />
                        </td>
                        <td className={clsx("px-4 py-2 text-right sm:px-5", offer.is_stale && "text-muted")}>
                          <PriceCell price={offer.under} best={offer.is_best_under} path={`offers[${index}].under`} label={`${offer.sportsbook.name} under`} dollars={offer.under_dollars} />
                        </td>
                      </>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel aria-labelledby="log-heading">
          <PanelHeader id="log-heading" title="Game log" description={<ExplainExempt reason="count">{`${log.length} games in this view, most recent first`}</ExplainExempt>} />
          <div className="max-h-96 overflow-auto" tabIndex={0} role="region" aria-label="Game log, scrollable">
            <table className="w-full border-collapse text-sm">
              <caption className="sr-only">Game log</caption>
              <thead className="sticky top-0 bg-surface">
                <tr className="text-left text-xs text-muted">
                  <th scope="col" className="px-4 py-2.5 font-medium sm:px-5">Date</th>
                  <th scope="col" className="px-2 py-2.5 font-medium">Opponent</th>
                  <th scope="col" className="px-2 py-2.5 text-right font-medium">{titleCase(market)}</th>
                  <th scope="col" className="px-4 py-2.5 text-right font-medium sm:px-5">Vs line</th>
                </tr>
              </thead>
              <tbody>
                {[...log].reverse().map((game) => (
                  <tr key={`${game.date}-${game.opponent.id}`} className="border-t border-line">
                    <td className="px-4 py-2.5 text-muted sm:px-5">
                      <time dateTime={game.date}>{formatDay(game.date)}</time>
                    </td>
                    <td className="px-2 py-2.5">
                      {game.is_home ? "vs" : "at"} {game.opponent.name}
                    </td>
                    <td className="num px-2 py-2.5 text-right font-medium">
                      <Explainable path={`game_log[${data.game_log.indexOf(game)}].value`} shown={game.value} label={`${formatDay(game.date)} ${titleCase(market)}`} text={String(game.value)}>
                        {game.value}
                      </Explainable>
                    </td>
                    <td className={clsx("px-4 py-2.5 text-right capitalize sm:px-5", game.result === "over" ? "text-accent" : "text-muted")}>
                      {game.result === "over" ? "▲ Over" : game.result === "under" ? "▽ Under" : "Push"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>
      </ExplainScope>
    </ExplainRoot>
      </Suspense>
    </>
  );
}
