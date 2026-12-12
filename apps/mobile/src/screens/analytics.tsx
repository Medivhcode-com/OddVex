import { StyleSheet, View } from 'react-native';

import { getBetAnalytics, getEntitlements, getTagResults } from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { AnalyticsRow, BetAnalytics } from '@/api/types';
import { BarRows, type BarRow } from '@/components/bar-rows';
import { ExplainExempt, ExplainRoot, ExplainScope, ExplainStat, type FigureParts, useExplainEnabled } from '@/components/explain';
import { Screen } from '@/components/screen';
import { Button, EmptyState, ErrorState, Notice, Panel, PanelHeading, SkeletonCards, Stat, StatGrid } from '@/components/states';
import { TagResults, TagResultsFailed } from '@/components/tag-results';
import { Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useFlag } from '@/providers/flags';
import { useOddsFormat } from '@/providers/odds-format';
import { openLogin, useSession } from '@/providers/session';
import { space } from '@/theme';
import { formatMoney, formatPercent, formatPrice, formatSignedPercent } from '@/utils/format';

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** "7 bets · $175.00 staked · profit −$12.50 · ROI −7.1% · win rate 42.9%", or "No settled bets". */
export function rowDetail(row: AnalyticsRow): string {
  if (row.bets === 0) return 'No settled bets';
  return [
    plural(row.bets, 'bet', 'bets'),
    `${formatMoney(row.staked)} staked`,
    `profit ${formatMoney(row.profit, { signed: true })}`,
    `ROI ${formatSignedPercent(row.roi)}`,
    `win rate ${formatPercent(row.win_rate)}`,
  ].join(' · ');
}

/** The same detail with each figure explainable: `at` is the row's path in the analytics answer (`by_month[2]`). */
export function rowFigures(row: AnalyticsRow, at: string): FigureParts | undefined {
  if (row.bets === 0) return undefined;
  const fig = (name: 'bets' | 'staked' | 'profit' | 'roi' | 'win_rate', text: string, label: string) => ({
    path: `${at}.${name}`,
    shown: row[name],
    text,
    label: `${row.label} ${label}`,
  });
  return [
    fig('bets', String(row.bets), 'bets'),
    row.bets === 1 ? ' bet · ' : ' bets · ',
    fig('staked', formatMoney(row.staked), 'staked'),
    ' staked · profit ',
    fig('profit', formatMoney(row.profit, { signed: true }), 'profit'),
    ' · ROI ',
    fig('roi', formatSignedPercent(row.roi), 'ROI'),
    ' · win rate ',
    fig('win_rate', formatPercent(row.win_rate), 'win rate'),
  ];
}

function breakdown(rows: readonly AnalyticsRow[], field: string): BarRow[] {
  return rows.map((row, index) => ({
    key: row.key,
    label: row.label,
    count: row.bets,
    detail: rowDetail(row),
    figures: rowFigures(row, `${field}[${index}]`),
  }));
}

/** A run described without praise or alarm: "2 losses in a row", "1 win", "No current run". */
export function streakText(streak: BetAnalytics['current_streak']): string {
  if (streak.kind === 'none' || streak.length === 0) return 'No current run';
  const word = streak.kind === 'win' ? plural(streak.length, 'win', 'wins') : plural(streak.length, 'loss', 'losses');
  return streak.length === 1 ? word : `${word} in a row`;
}

function Section({
  title,
  description,
  countInDescription = false,
  children,
}: {
  title: string;
  description?: string;
  /** The description is a count of rows (`count`, F07): not a calculation to explain. */
  countInDescription?: boolean;
  children: React.ReactNode;
}) {
  const heading = <PanelHeading title={title} description={description} />;
  return (
    <Panel>
      <View style={styles.block}>
        {countInDescription ? <ExplainExempt reason="count">{heading}</ExplainExempt> : heading}
        {children}
      </View>
    </Panel>
  );
}

function Loaded({ data }: { data: BetAnalytics }) {
  const { format } = useOddsFormat();
  if (data.settled_count === 0) {
    return (
      <EmptyState
        title="No settled bets yet"
        body="Analytics are built from settled bets only. Settle a bet in the tracker and its numbers show up here."
      />
    );
  }
  const { clv } = data;
  return (
    <>
      {data.sample_note ? (
        // The API's note names the count of settled bets and its own threshold.
        <ExplainExempt reason="count">
          <Notice tone="warn" title="Small sample" text={data.sample_note} />
        </ExplainExempt>
      ) : null}

      <Section title="Overview" description={plural(data.settled_count, 'settled bet', 'settled bets')} countInDescription>
          <StatGrid>
            {data.average_stake === null || data.average_stake === undefined ? (
              <Stat label="Average stake" value="n/a" />
            ) : (
              <ExplainStat
                label="Average stake"
                figures={[{ path: 'average_stake', shown: data.average_stake, text: formatMoney(data.average_stake), label: 'Average stake' }]}
              />
            )}
            {data.average_odds ? (
              <ExplainStat
                label="Average odds"
                figures={[{ path: 'average_odds', shown: data.average_odds, text: formatPrice(data.average_odds, format), label: 'Average odds' }]}
                hint={{ words: "Mean of the bets' decimal odds" }}
              />
            ) : (
              <Stat label="Average odds" value="n/a" hint="Mean of the bets' decimal odds" />
            )}
            <ExplainStat
              label="Settled bets"
              figures={[{ path: 'settled_count', shown: data.settled_count, text: String(data.settled_count), label: 'Settled bets' }]}
            />
          </StatGrid>
        </Section>

      <Section title="By odds" description="Grouped by the price of the bet, shortest prices first.">
        <BarRows label="Results by odds band" rows={breakdown(data.by_odds_band, 'by_odds_band')} />
      </Section>

      <Section title="By weekday" description="The day the bet was placed, in UTC.">
        <BarRows label="Results by weekday" rows={breakdown(data.by_weekday, 'by_weekday')} />
      </Section>

      <Section title="By month" description="The month the bet was settled, in UTC.">
        {data.by_month.length ? (
          <BarRows label="Results by month" rows={breakdown(data.by_month, 'by_month')} />
        ) : (
          <Txt variant="secondary" tone="muted">
            No months to show yet.
          </Txt>
        )}
      </Section>

      <Section title="Runs" description="Consecutive wins or losses. A push or a void neither extends nor ends a run.">
        <StatGrid>
          <ExplainStat
            label="Current run"
            figures={[{ path: 'current_streak.length', shown: data.current_streak.length, text: streakText(data.current_streak), label: 'Current run' }]}
          />
          <ExplainStat
            label="Longest run of wins"
            figures={[{ path: 'longest_win_streak', shown: data.longest_win_streak, text: String(data.longest_win_streak), label: 'Longest run of wins' }]}
          />
          <ExplainStat
            label="Longest run of losses"
            figures={[{ path: 'longest_loss_streak', shown: data.longest_loss_streak, text: String(data.longest_loss_streak), label: 'Longest run of losses' }]}
          />
        </StatGrid>
        {data.streak_note ? (
          <Txt variant="secondary" tone="muted">
            {data.streak_note}
          </Txt>
        ) : null}
      </Section>

      <Section title="Closing line value" description="How the price you took compares with the closing price, where one was recorded on every leg.">
        {clv.sample === 0 ? (
          <Txt variant="secondary" tone="muted">
            No settled bet has a closing price on every leg yet.
          </Txt>
        ) : (
          <>
            <StatGrid>
              <ExplainStat
                label="Average"
                figures={[{ path: 'clv.average', shown: clv.average, text: formatSignedPercent(clv.average), label: 'Average closing line value' }]}
                hintParts={[
                  'From ',
                  { path: 'clv.sample', shown: clv.sample, text: String(clv.sample), label: 'Bets with a closing price' },
                  clv.sample === 1 ? ' bet' : ' bets',
                ]}
              />
              <ExplainStat
                label="Share above the close"
                figures={[{ path: 'clv.share_beating_close', shown: clv.share_beating_close, text: formatPercent(clv.share_beating_close), label: 'Share above the close' }]}
                hint={{ words: 'Bets with a value above 0' }}
                hintIsEcho
              />
            </StatGrid>
            <BarRows
              label="Closing line value by size"
              rows={clv.buckets.map((bucket, index) => ({
                key: bucket.key,
                label: bucket.label,
                count: bucket.count,
                detail: plural(bucket.count, 'bet', 'bets'),
                figures: [
                  { path: `clv.buckets[${index}].count`, shown: bucket.count, text: String(bucket.count), label: `${bucket.label} bets` },
                  bucket.count === 1 ? ' bet' : ' bets',
                ],
              }))}
            />
          </>
        )}
      </Section>

      <Section title="Stake sizes" description="How many settled bets fall in each stake range.">
        {data.stake_distribution.length ? (
          <BarRows
            label="Bets by stake size"
            rows={data.stake_distribution.map((bucket, index) => ({
              key: bucket.key,
              label: bucket.label,
              count: bucket.bets,
              detail: `${plural(bucket.bets, 'bet', 'bets')} · ${formatMoney(bucket.staked)} staked`,
              figures: [
                { path: `stake_distribution[${index}].bets`, shown: bucket.bets, text: String(bucket.bets), label: `${bucket.label} bets` },
                bucket.bets === 1 ? ' bet · ' : ' bets · ',
                { path: `stake_distribution[${index}].staked`, shown: bucket.staked, text: formatMoney(bucket.staked), label: `${bucket.label} staked` },
                ' staked',
              ],
            }))}
          />
        ) : (
          <Txt variant="secondary" tone="muted">
            No stakes to show yet.
          </Txt>
        )}
      </Section>

      {data.note ? (
        <Txt variant="caption" tone="muted">
          {data.note}
        </Txt>
      ) : null}
    </>
  );
}

/**
 * Results by tag (F15), under the breakdowns while `bet_tags` is on and the plan includes them. While the flag is off
 * nothing is read for it: the screen makes exactly the requests it made before bet tags.
 */
// Inside the screen's ExplainRoot; the panel brings its own scope (`tag_results`).
function TagResultsPart({ userId, revision }: { userId: string; revision: number }) {
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  const allowed = mayUse(entitlements.data, 'bet_tags.results');
  const results = useResource(`bet-tag-results:${userId}:${allowed}`, (signal) => (allowed ? getTagResults(signal) : Promise.resolve(null)), revision);
  if (results.data) return <TagResults results={results.data} />;
  return results.status === 'error' ? <TagResultsFailed /> : null;
}

function SignedIn({ userId }: { userId: string }) {
  const { revision } = useSession();
  const tagsOn = useFlag('bet_tags');
  const analytics = useResource(`bet-analytics:${userId}`, getBetAnalytics, revision.bets);
  // Analytics figures are rebuilt from the account by the server when explained: no reload (F07).
  const explain = useExplainEnabled();
  return (
    <Screen refreshing={analytics.refreshing} onRefresh={analytics.reload}>
      <ExplainRoot state={explain}>
      <ExplainScope carrier="analytics" source={{ kind: 'analytics' }}>
      <Txt variant="secondary" tone="muted">
        A record of your settled bets. Past results don&apos;t predict future ones.
      </Txt>
      {analytics.status === 'loading' ? (
        <SkeletonCards label="Loading your analytics" />
      ) : analytics.status === 'error' || !analytics.data ? (
        <ErrorState error={analytics.error} onRetry={analytics.reload} />
      ) : (
        <>
          {analytics.error !== undefined ? <Notice text="Couldn't refresh. Showing the last results loaded." /> : null}
          <Loaded data={analytics.data} />
          {tagsOn ? <TagResultsPart userId={userId} revision={revision.bets} /> : null}
        </>
      )}
      </ExplainScope>
      </ExplainRoot>
    </Screen>
  );
}

/** Breakdowns of the user's settled bets (`GET /v1/bets/analytics`, flag `tracker_analytics`). Every number is the API's. */
export function AnalyticsScreen() {
  const session = useSession();
  if (session.status === 'loading') {
    return (
      <Screen>
        <SkeletonCards label="Checking your account" count={2} />
      </Screen>
    );
  }
  if (!session.user) {
    return (
      <Screen>
        <EmptyState title="Log in to see your analytics" body="Analytics are built from the bets you track, which are private to your account.">
          <Button label="Log in" variant="secondary" onPress={openLogin} />
        </EmptyState>
      </Screen>
    );
  }
  return <SignedIn userId={session.user.id} />;
}

const styles = StyleSheet.create({ block: { gap: space[3] } });
