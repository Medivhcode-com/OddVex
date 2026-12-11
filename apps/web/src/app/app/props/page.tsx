import type { Metadata } from "next";
import Link from "next/link";
import { DollarAmounts, DollarCaption } from "@/components/app/dollar-amounts";
import { Explainable, ExplainablePrice, ExplainBanner, ExplainRoot, ExplainScope } from "@/components/app/explain";
import { earliestAsOf } from "@/lib/explain";
import { PageHeader } from "@/components/app/page-header";
import { Meter } from "@/components/ui/charts";
import { EmptyState, Notice, Panel, Segmented } from "@/components/ui/primitives";
import { api, withQuery } from "@/lib/api";
import { explainMode } from "@/lib/explain-page";
import { formatLine, formatPercent, titleCase } from "@/lib/format";
import { getLeagues, pick } from "@/lib/leagues";
import type { PropBoardRow } from "@/lib/types";
import { QuietScreen } from "@/components/app/quiet-screen";
import { quietPaused } from "@/lib/quiet-server";

export const metadata: Metadata = { title: "Player props" };

export default async function PropsPage({ searchParams }: { searchParams: Promise<{ league?: string; market?: string; explain?: string }> }) {
  if (await quietPaused()) return <QuietScreen />;
  const params = await searchParams;
  const mode = await explainMode("/app/props", params);
  const leagues = await getLeagues();
  const league = pick(params.league, leagues.map((l) => l.key), leagues[0]?.key ?? "nba");
  const all = await api<PropBoardRow[]>("/v1/props", { query: { league, ...mode.query } });
  const markets = [...new Set(all.map((row) => row.market))];
  const market = pick(params.market, ["all", ...markets], "all");
  const rows = market === "all" ? all : all.filter((row) => row.market === market);
  const href = (next: { league?: string; market?: string }) =>
    withQuery("/app/props", { league: next.league ?? league, market: next.league ? undefined : (next.market ?? market) === "all" ? undefined : (next.market ?? market) });

  return (
    <ExplainRoot enabled={mode.enabled} open={mode.open} base={mode.base}>
      <PageHeader title="Player props" description="Tonight's posted props with the consensus line, best prices and each player's last ten games against that line." />
      {mode.explaining ? <ExplainBanner asOf={earliestAsOf(all.map((row) => row.provenance?.as_of))} base={mode.base} /> : null}
      <div className="mb-5 space-y-1">
        <Segmented label="League" current={league} options={leagues.map((l) => ({ value: l.key, label: l.name, href: href({ league: l.key }) }))} />
        {markets.length > 1 ? (
          <Segmented
            label="Stat"
            current={market}
            options={[{ value: "all", label: "All stats", href: href({ market: "all" }) }, ...markets.map((m) => ({ value: m, label: titleCase(m), href: href({ market: m }) }))]}
          />
        ) : null}
      </div>
      <div className="mb-5">
        <Notice>Hit rate is how often the player went over this line in recent games. It is a record of the past, not a prediction.</Notice>
      </div>
      <DollarCaption answer={rows} className="mb-3" />
      <Panel>
        {rows.length === 0 ? (
          <EmptyState title="No props posted for this league">Props appear when sportsbooks open player markets for upcoming games.</EmptyState>
        ) : (
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Table, scrolls sideways">
            <table className="w-full min-w-[44rem] border-collapse text-sm">
              <caption className="sr-only">Player props board</caption>
              <thead>
                <tr className="text-left text-xs text-muted">
                  <th scope="col" className="px-4 py-2.5 font-medium sm:px-5">Player</th>
                  <th scope="col" className="px-2 py-2.5 font-medium">Stat</th>
                  <th scope="col" className="px-2 py-2.5 text-right font-medium">Line</th>
                  <th scope="col" className="px-2 py-2.5 text-right font-medium">Best over</th>
                  <th scope="col" className="px-2 py-2.5 text-right font-medium">Best under</th>
                  <th scope="col" className="px-4 py-2.5 font-medium sm:px-5" data-explain-exempt="echo">Over rate, last 10</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={`${row.player.id}-${row.market}`} className="border-t border-line">
                    <ExplainScope carrier={`propboard:${row.player.id}:${row.market}`} source={row.provenance ? { kind: "record", provenance: row.provenance } : null}>
                    <th scope="row" className="px-4 py-3 text-left font-medium sm:px-5">
                      <Link href={`/app/props/${row.player.id}?market=${row.market}`} className="underline decoration-line-strong underline-offset-4 hover:decoration-ink">
                        {row.player.name}
                      </Link>
                      <span className="block text-xs font-normal text-muted">
                        {row.event.away_team.abbreviation} at {row.event.home_team.abbreviation}
                      </span>
                    </th>
                    <td className="px-2 py-3">{titleCase(row.market)}</td>
                    <td className="num px-2 py-3 text-right font-medium">
                      {row.consensus_line === null || row.consensus_line === undefined ? (
                        "n/a"
                      ) : (
                        <Explainable path="consensus_line" shown={row.consensus_line} label={`${row.player.name} consensus line`} text={formatLine(row.consensus_line)}>
                          {formatLine(row.consensus_line)}
                        </Explainable>
                      )}
                    </td>
                    {[row.best_over, row.best_under].map((best, i) => (
                      <td key={i} className="px-2 py-3 text-right">
                        {best ? (
                          <>
                            <ExplainablePrice
                              path={i === 0 ? "best_over.price" : "best_under.price"}
                              price={best.price}
                              label={`${row.player.name} best ${i === 0 ? "over" : "under"}`}
                              className="font-medium"
                            />
                            <span className="block text-xs text-muted">{best.sportsbook.name}</span>
                            <DollarAmounts dollars={best.dollars} />
                          </>
                        ) : (
                          <span className="text-xs text-muted">None open</span>
                        )}
                      </td>
                    ))}
                    <td className="px-4 py-3 sm:px-5">
                      {row.l10_hit_rate === null || row.l10_hit_rate === undefined ? (
                        <span className="text-xs text-muted">Not enough games</span>
                      ) : (
                        <div className="flex min-w-32 items-center gap-3">
                          <Explainable path="l10_hit_rate" shown={row.l10_hit_rate} label={`${row.player.name} over rate, last 10`} text={formatPercent(row.l10_hit_rate, 0)} className="num w-12">
                            {formatPercent(row.l10_hit_rate, 0)}
                          </Explainable>
                          <Meter value={row.l10_hit_rate} label={`${row.player.name} over rate`} />
                          <span className="num text-xs text-muted">
                            n=
                            <Explainable path="l10_sample" shown={row.l10_sample} label={`${row.player.name} games counted`} text={String(row.l10_sample)}>
                              {row.l10_sample}
                            </Explainable>
                          </span>
                        </div>
                      )}
                    </td>
                    </ExplainScope>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </ExplainRoot>
  );
}
