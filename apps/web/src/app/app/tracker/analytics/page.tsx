import type { Metadata } from "next";
import type { Schemas } from "@oddvex/types";
import { Explainable, ExplainablePrice, ExplainExempt, ExplainRoot, ExplainScope } from "@/components/app/explain";
import { PageHeader } from "@/components/app/page-header";
import { TagResults, TagResultsFailed } from "@/components/app/tag-results";
import { Meter } from "@/components/ui/charts";
import { ButtonLink, EmptyState, Notice, Panel, PanelHeader, Stat } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { flagOn, getFlags, requireFlag } from "@/lib/flags";
import { formatMoney, formatPercent, formatSignedPercent, formatStreak, shareOf, typographicMinus } from "@/lib/format";
import { mayUse } from "@/lib/may-use";
import { currentUser } from "@/lib/session";
import type { TagResults as TagResultsT } from "@/lib/types";

export const metadata: Metadata = { title: "Tracker analytics" };

/** `streak_note` and `sample_note` are optional: each is rendered only when the API sends one. */
type Analytics = Schemas["BetAnalyticsOut"];
type GroupRow = Schemas["AnalyticsRowOut"];

const DESCRIPTION = "Your settled bets by price, weekday and month, with streaks, closing line value and stake sizes. A record of what happened, not a forecast.";

function profitClass(profit: number) {
  return profit > 0 ? "text-accent" : profit < 0 ? "text-error" : "";
}

/** The count with a bar for its share of the total. The number carries the meaning; the bar repeats it. */
function CountWithBar({ count, total, label, path }: { count: number; total: number; label: string; path: string }) {
  return (
    <span className="flex items-center justify-end gap-2">
      <Meter value={shareOf(count, total)} label={`${label}: ${count} of ${total} bets`} className="w-16 shrink-0 sm:w-24" />
      <Figure path={path} shown={count} label={`${label} bets`} text={String(count)} className="num w-8 text-right" />
    </span>
  );
}

/** An analytics figure: rebuilt by the server from the account when explained. */
function Figure({ path, shown, label, text, className, idSuffix }: { path: string; shown: unknown; label: string; text: string; className?: string; idSuffix?: string }) {
  return (
    <Explainable path={path} shown={shown} label={label} text={text} className={className} idSuffix={idSuffix}>
      {text}
    </Explainable>
  );
}

function ScrollTable({ children, minWidth = "min-w-[38rem]" }: { children: React.ReactNode; minWidth?: string }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Table, scrolls sideways">
      <table className={`w-full ${minWidth} border-collapse text-sm`}>{children}</table>
    </div>
  );
}

function GroupTable({ id, field, title, description, groupLabel, rows, total, figures = false }: { id: string; field: string; title: string; description: string; groupLabel: string; rows: GroupRow[]; total: number; figures?: boolean }) {
  return (
    <Panel aria-labelledby={id}>
      <PanelHeader id={id} title={title} description={description} />
      {rows.length === 0 ? (
        <p className="px-5 py-6 text-sm text-muted">No settled bets in this view yet.</p>
      ) : (
        <ScrollTable>
          <caption className="sr-only">{title}: bets, staked, profit, return on investment and win rate</caption>
          <thead>
            <tr className="text-xs text-muted">
              <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">{groupLabel}</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Bets</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Staked</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">Profit</th>
              <th scope="col" className="px-2 py-2 text-right font-medium">ROI</th>
              <th scope="col" className="px-4 py-2 text-right font-medium sm:px-5">Win rate</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => {
              const label = typographicMinus(row.label);
              const at = `${field}[${index}]`;
              return (
                <tr key={row.key} className="border-t border-line">
                  <th scope="row" className={`${figures ? "num " : ""}whitespace-nowrap px-4 py-2.5 text-left font-medium sm:px-5`}>
                    <ExplainExempt reason="identifier">{label}</ExplainExempt>
                  </th>
                  <td className="px-2 py-2.5"><CountWithBar count={row.bets} total={total} label={label} path={`${at}.bets`} /></td>
                  <td className="num px-2 py-2.5 text-right text-muted"><Figure path={`${at}.staked`} shown={row.staked} label={`${label} staked`} text={formatMoney(row.staked)} /></td>
                  <td className={`num px-2 py-2.5 text-right ${profitClass(row.profit)}`}>
                    <Figure path={`${at}.profit`} shown={row.profit} label={`${label} profit`} text={formatMoney(row.profit, { signed: true })} />
                  </td>
                  <td className="num px-2 py-2.5 text-right text-muted"><Figure path={`${at}.roi`} shown={row.roi} label={`${label} ROI`} text={formatPercent(row.roi)} /></td>
                  <td className="num px-4 py-2.5 text-right text-muted sm:px-5">
                    <Figure path={`${at}.win_rate`} shown={row.win_rate} label={`${label} win rate`} text={formatPercent(row.win_rate)} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </ScrollTable>
      )}
    </Panel>
  );
}

export default async function TrackerAnalyticsPage() {
  await requireFlag("tracker_analytics");
  const user = await currentUser();
  if (!user) {
    return (
      <>
        <PageHeader title="Tracker analytics" description={DESCRIPTION} />
        <Panel>
          <EmptyState
            title="Log in to see your analytics"
            action={
              <div className="flex gap-3">
                <ButtonLink href="/signup?next=/app/tracker/analytics">Create an account</ButtonLink>
                <ButtonLink href="/login?next=/app/tracker/analytics" variant="secondary">Log in</ButtonLink>
              </div>
            }
          >
            Analytics are computed from the bets you track, and are private to your account.
          </EmptyState>
        </Panel>
      </>
    );
  }

  const data = await api<Analytics>("/v1/bets/analytics", { auth: true });
  const back = (
    <ButtonLink href="/app/tracker" variant="secondary">
      Back to the tracker
    </ButtonLink>
  );

  if (data.settled_count === 0) {
    return (
      <>
        <PageHeader title="Tracker analytics" description={DESCRIPTION} actions={back} />
        <Panel>
          <EmptyState title="No settled bets yet" action={<ButtonLink href="/app/tracker">Open the tracker</ButtonLink>}>
            Analytics use settled bets only. Log a bet and settle it, and the breakdowns appear here.
          </EmptyState>
        </Panel>
      </>
    );
  }

  const total = data.settled_count;
  const clv = data.clv;

  const flags = await getFlags();
  const explainOn = flagOn(flags, "tap_to_explain");
  // Bet tags (F15): results by tag live here while this page is on. Nothing is read for them
  // while `bet_tags` is off or the account's plan does not include them. A failed read shows
  // one line in their place ("failed"); the rest of the page stays.
  const tagResults: TagResultsT | "failed" | null =
    flagOn(flags, "bet_tags") &&
    mayUse(await api<Schemas["EntitlementsOut"]>("/v1/me/entitlements", { auth: true }).catch(() => null), "bet_tags.results")
      ? await api<TagResultsT>("/v1/bet-tags/results", { auth: true }).catch(() => "failed" as const)
      : null;

  return (
    <ExplainRoot enabled={explainOn} open={null} base="/app/tracker/analytics">
      <ExplainScope carrier="analytics" source={{ kind: "analytics" }}>
      <PageHeader title="Tracker analytics" description={DESCRIPTION} actions={back} />
      <div className="space-y-5">
        {data.sample_note ? (
          <Notice tone="warn" title="Small sample">
            <ExplainExempt reason="count">{data.sample_note}</ExplainExempt>
          </Notice>
        ) : null}

        <Panel aria-labelledby="analytics-overview">
          <PanelHeader
            id="analytics-overview"
            title="Overview"
            description={
              <>
                <Figure path="settled_count" shown={total} label="Settled bets" text={String(total)} idSuffix=":heading" /> settled {total === 1 ? "bet" : "bets"}
              </>
            }
          />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-3">
            <Stat
              label="Average stake"
              value={
                data.average_stake === null || data.average_stake === undefined ? (
                  "n/a"
                ) : (
                  <Figure path="average_stake" shown={data.average_stake} label="Average stake" text={formatMoney(data.average_stake)} />
                )
              }
              hint="Void bets left out"
            />
            <Stat
              label="Average odds"
              value={data.average_odds ? <ExplainablePrice path="average_odds" price={data.average_odds} label="Average odds" /> : "n/a"}
              hint="Mean of decimal odds, not weighted by stake"
            />
            <Stat label="Settled bets" value={<Figure path="settled_count" shown={total} label="Settled bets" text={String(total)} />} />
          </dl>
        </Panel>

        <Panel aria-labelledby="analytics-streaks">
          <PanelHeader id="analytics-streaks" title="Streaks" description="Consecutive wins or losses in the order bets settled. A push or a void neither extends nor ends a run." />
          <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-3">
            <Stat
              label="Current run"
              value={
                <Figure
                  path="current_streak.length"
                  shown={data.current_streak.length}
                  label="Current run"
                  text={formatStreak(data.current_streak.kind, data.current_streak.length)}
                />
              }
            />
            <Stat
              label="Longest run of wins"
              value={<Figure path="longest_win_streak" shown={data.longest_win_streak} label="Longest run of wins" text={String(data.longest_win_streak)} />}
            />
            <Stat
              label="Longest run of losses"
              value={<Figure path="longest_loss_streak" shown={data.longest_loss_streak} label="Longest run of losses" text={String(data.longest_loss_streak)} />}
            />
          </dl>
          {data.streak_note ? <p className="border-t border-line px-4 py-2.5 text-sm text-muted sm:px-5">{data.streak_note}</p> : null}
        </Panel>

        <GroupTable id="analytics-bands" title="By odds band" description="Grouped by the price of the bet. A parlay uses its combined price." groupLabel="American odds" field="by_odds_band" rows={data.by_odds_band} total={total} figures />
        <GroupTable id="analytics-weekdays" title="By weekday" description="The day the bet was placed, in UTC." groupLabel="Day" field="by_weekday" rows={data.by_weekday} total={total} />
        <GroupTable id="analytics-months" title="By month" description="The month the bet was settled, in UTC." groupLabel="Month" field="by_month" rows={data.by_month} total={total} />

        <Panel aria-labelledby="analytics-clv">
          <PanelHeader id="analytics-clv" title="Closing line value" description="Bets with a closing price recorded on every leg. Closing prices are entered by you or the import source and are not verified." />
          {clv.sample === 0 ? (
            <p className="px-5 py-6 text-sm text-muted">No settled bet has a closing price yet. Add one when you edit a bet to see how your prices compare with the close.</p>
          ) : (
            <>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-5 p-4 sm:p-5 md:grid-cols-3">
                <Stat label="Bets with a closing price" value={<Figure path="clv.sample" shown={clv.sample} label="Bets with a closing price" text={String(clv.sample)} />} />
                <Stat
                  label="Average CLV"
                  value={<Figure path="clv.average" shown={clv.average} label="Average CLV" text={formatSignedPercent(clv.average, 2)} />}
                  hint="Price taken against the closing price"
                />
                <Stat
                  label="Share above the close"
                  value={<Figure path="clv.share_beating_close" shown={clv.share_beating_close} label="Share above the close" text={formatPercent(clv.share_beating_close)} />}
                  hint={<ExplainExempt reason="echo">Bets with CLV above 0</ExplainExempt>}
                />
              </dl>
              <div className="border-t border-line">
                <ScrollTable minWidth="min-w-[20rem]">
                  <caption className="sr-only">Closing line value: number of bets in each range</caption>
                  <thead>
                    <tr className="text-xs text-muted">
                      <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">CLV range</th>
                      <th scope="col" className="px-4 py-2 text-right font-medium sm:px-5">Bets</th>
                    </tr>
                  </thead>
                  <tbody>
                    {clv.buckets.map((bucket, index) => {
                      const label = typographicMinus(bucket.label);
                      return (
                        <tr key={bucket.key} className="border-t border-line">
                          <th scope="row" className="num whitespace-nowrap px-4 py-2.5 text-left font-medium sm:px-5">
                            <ExplainExempt reason="identifier">{label}</ExplainExempt>
                          </th>
                          <td className="px-4 py-2.5 sm:px-5"><CountWithBar count={bucket.count} total={clv.sample} label={label} path={`clv.buckets[${index}].count`} /></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </ScrollTable>
              </div>
              <p className="border-t border-line px-4 py-2.5 text-sm text-muted sm:px-5">
                CLV describes the prices you took over many bets. It does not say whether any one bet wins.
              </p>
            </>
          )}
        </Panel>

        <Panel aria-labelledby="analytics-stakes">
          <PanelHeader id="analytics-stakes" title="Stake sizes" description="How many bets fall in each stake range, and the amount staked there." />
          <ScrollTable minWidth="min-w-[24rem]">
            <caption className="sr-only">Stake sizes: bets and amount staked in each range</caption>
            <thead>
              <tr className="text-xs text-muted">
                <th scope="col" className="px-4 py-2 text-left font-medium sm:px-5">Stake</th>
                <th scope="col" className="px-2 py-2 text-right font-medium">Bets</th>
                <th scope="col" className="px-4 py-2 text-right font-medium sm:px-5">Staked</th>
              </tr>
            </thead>
            <tbody>
              {data.stake_distribution.map((bucket, index) => (
                <tr key={bucket.key} className="border-t border-line">
                  <th scope="row" className="num whitespace-nowrap px-4 py-2.5 text-left font-medium sm:px-5">
                    <ExplainExempt reason="identifier">{bucket.label}</ExplainExempt>
                  </th>
                  <td className="px-2 py-2.5"><CountWithBar count={bucket.bets} total={total} label={bucket.label} path={`stake_distribution[${index}].bets`} /></td>
                  <td className="num px-4 py-2.5 text-right text-muted sm:px-5">
                    <Figure path={`stake_distribution[${index}].staked`} shown={bucket.staked} label={`${bucket.label} staked`} text={formatMoney(bucket.staked)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </ScrollTable>
        </Panel>

        <p className="max-w-3xl text-sm text-muted">{data.note}</p>
      </div>
      </ExplainScope>
      {tagResults ? (
        <div className="mt-5">{tagResults === "failed" ? <TagResultsFailed /> : <TagResults results={tagResults} />}</div>
      ) : null}
    </ExplainRoot>
  );
}
