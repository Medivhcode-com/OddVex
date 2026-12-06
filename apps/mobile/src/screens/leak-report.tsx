import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { ApiError, getEntitlements, getLeakBreakdown, getLeakReport } from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { LeakBet, LeakBreakdown, LeakWeek } from '@/api/types';
import { Price } from '@/components/price';
import { Screen } from '@/components/screen';
import { Button, EmptyState, ErrorState, Notice, Panel, PanelHeading, SkeletonCards, Stat, StatGrid } from '@/components/states';
import { Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useFlag } from '@/providers/flags';
import { openLogin, useSession } from '@/providers/session';
import { space } from '@/theme';
import { formatMoney, formatPercent, formatSignedPercent, formatStart } from '@/utils/format';
import { leakBreakdownUnavailableText, leakIntervalText, leakOverpaidText, leakReasonLabel } from '@/utils/leak';

/**
 * Leak Report (F03): what the user's bets of one week cost beyond the vig. The API computes every figure, every
 * interval and every reason and says which weeks can be opened; this screen only chooses words for them.
 */

type Reasons = { reason: string; count: number }[] | null | undefined;

function ReasonList({ reasons, maxGap }: { reasons: Reasons; maxGap: number | null | undefined }) {
  if (!reasons || reasons.length === 0) return null;
  return (
    <View style={styles.list}>
      {reasons.map((item) => (
        <Txt key={item.reason} variant="caption" tone="muted">
          {`${item.count} ${item.count === 1 ? 'bet' : 'bets'}: ${leakReasonLabel(item.reason, maxGap)}`}
        </Txt>
      ))}
    </View>
  );
}

function NotPriced({ maxBets }: { maxBets: number | null | undefined }) {
  return <Txt variant="secondary" tone="muted">{maxBets ? `This week has more than ${maxBets} bets, so it is not priced.` : 'This week has too many bets to price.'}</Txt>;
}

function Headline({ report }: { report: LeakWeek }) {
  const { cost, results, clv } = report;
  const maxGap = report.max_gap_seconds;
  const minSample = report.min_interval_sample;
  return (
    <>
      <Panel>
        <View style={styles.block}>
          <PanelHeading
            title="Paid above the best price at your books"
            description="Per bet, the stake times one less your price over the best price at your books when you placed it."
          />
          {cost && cost.status === 'ok' ? (
            <StatGrid>
              <Stat label="Paid above the best price" value={leakOverpaidText(cost.overpaid, cost.priced)} hint={`On ${cost.priced ?? 0} of ${report.bets_count ?? 0} bets OddVex could price`} />
              <Stat label="Share of the amount staked" value={formatPercent(cost.share)} hint={leakIntervalText(cost.share_low, cost.share_high, cost.interval_reason, minSample)} />
              <Stat label="At or above the best price" value={`${cost.at_or_better ?? 0} of ${cost.priced ?? 0}`} />
            </StatGrid>
          ) : (
            <NotPriced maxBets={report.max_bets} />
          )}
          {report.placement_pruning_possible ? (
            <Txt variant="caption" tone="muted">
              Older placement captures of popular games are not all kept, so some bets of this week can no longer be priced.
            </Txt>
          ) : null}
          <ReasonList reasons={cost?.reasons} maxGap={maxGap} />
        </View>
      </Panel>
      <Panel>
        <View style={styles.block}>
          <PanelHeading
            title="Your prices against the best close at your books"
            description="Your price over the best price at your books at the last capture before the start, less one. It can differ from the tracker's closing line value, which uses the closing price recorded on the bet."
          />
          {clv && clv.status === 'ok' ? (
            <StatGrid>
              <Stat label="Average" value={formatSignedPercent(clv.average)} hint={leakIntervalText(clv.low, clv.high, clv.interval_reason, minSample, true)} />
              <Stat label="Better than the close" value={`${clv.beat_close ?? 0} of ${clv.sample ?? 0}`} />
              <Stat label="Games not closed yet" value={String(clv.pending_close ?? 0)} />
            </StatGrid>
          ) : (
            <NotPriced maxBets={report.max_bets} />
          )}
          <ReasonList reasons={clv?.reasons} maxGap={maxGap} />
        </View>
      </Panel>
      {results ? (
        <Panel>
          <View style={styles.block}>
            <PanelHeading title="Net result" description={`${results.sample} settled bets with a recorded result; ${results.pending} open.`} />
            <StatGrid>
              <Stat label="Profit" value={formatMoney(results.profit, { signed: true })} hint={`${formatMoney(results.staked)} staked`} />
              <Stat label="ROI" value={formatPercent(results.roi)} hint={leakIntervalText(results.roi_low, results.roi_high, results.interval_reason, minSample, true)} />
            </StatGrid>
          </View>
        </Panel>
      ) : null}
    </>
  );
}

function BetItem({ bet, maxGap }: { bet: LeakBet; maxGap: number | null | undefined }) {
  return (
    <View style={styles.list} accessible>
      <Txt variant="secondary" weight="semibold">
        {bet.selection || bet.bet_type}
      </Txt>
      <Txt variant="caption" tone="muted">
        {`${formatStart(bet.placed_at)} · stake ${formatMoney(bet.stake)}`}
      </Txt>
      <View style={styles.row}>
        <Txt variant="caption">Your price </Txt>
        <Price price={bet.your_price} />
        {bet.best ? (
          <>
            <Txt variant="caption">{`  Best at your books (${bet.best.sportsbook.name}) `}</Txt>
            <Price price={bet.best.price} />
          </>
        ) : null}
      </View>
      <Txt variant="caption">
        {bet.overpaid === null || bet.overpaid === undefined
          ? `Paid above: ${bet.cost_reason ? leakReasonLabel(bet.cost_reason, maxGap) : 'n/a'}`
          : `Paid above: ${formatMoney(bet.overpaid)}`}
      </Txt>
      <Txt variant="caption">
        {bet.clv === null || bet.clv === undefined
          ? `Against the close: ${bet.clv_reason ? leakReasonLabel(bet.clv_reason, maxGap) : 'n/a'}`
          : `Against the close: ${formatSignedPercent(bet.clv)}`}
      </Txt>
    </View>
  );
}

function Breakdown({ breakdown }: { breakdown: LeakBreakdown }) {
  const maxGap = breakdown.max_gap_seconds;
  const minSample = breakdown.min_interval_sample;
  return (
    <>
      <Panel>
        <View style={styles.block}>
          <PanelHeading title="Results by bet type" description="The ROI is over settled bets with a recorded profit, void bets left out; open bets count in the number of bets only." />
          {(breakdown.by_bet_type ?? []).map((row) => (
            <View key={row.key} style={styles.list} accessible>
              <Txt variant="secondary">
                {`${row.key}: ${row.bets} ${row.bets === 1 ? 'bet' : 'bets'}, ${row.sample} in the ROI · ${formatMoney(row.staked)} staked · profit ${formatMoney(row.profit, { signed: true })} · ROI ${formatPercent(row.roi)}`}
              </Txt>
              <Txt variant="caption" tone="muted">
                {leakIntervalText(row.roi_low, row.roi_high, row.interval_reason, minSample, true)}
              </Txt>
            </View>
          ))}
        </View>
      </Panel>
      <Panel>
        <View style={styles.block}>
          <PanelHeading title="Each bet" />
          {breakdown.bets_status === 'too_many_bets' ? (
            <Txt variant="secondary" tone="muted">{breakdown.max_bets ? `This week has more than ${breakdown.max_bets} bets, so bets are not listed.` : 'This week has too many bets to list.'}</Txt>
          ) : (
            (breakdown.bets ?? []).map((bet) => <BetItem key={bet.bet_id} bet={bet} maxGap={maxGap} />)
          )}
        </View>
      </Panel>
    </>
  );
}

function requiredPlan(details: unknown): string | null {
  if (details && typeof details === 'object' && 'required_plan' in details) {
    const plan = (details as { required_plan?: unknown }).required_plan;
    return typeof plan === 'string' ? plan : null;
  }
  return null;
}

/** The breakdown, fetched again whenever the headline is: after a bet changes (`revision`) and on pull-to-refresh. */
function BreakdownPanels({ userId, week, revision }: { userId: string; week: string; revision: number }) {
  const breakdown = useResource(`leak-breakdown:${userId}:${week}`, (signal) => getLeakBreakdown(week, signal), revision);
  if (breakdown.status === 'error') {
    const status = breakdown.error instanceof ApiError ? breakdown.error.status : null;
    return <Notice title="Breakdown not shown" text={leakBreakdownUnavailableText(status)} />;
  }
  if (!breakdown.data || breakdown.data.suppressed) return null;
  return <Breakdown breakdown={breakdown.data} />;
}

function SignedIn({ userId }: { userId: string }) {
  const { revision } = useSession();
  const [week, setWeek] = useState<string | null>(null);
  const [pulls, setPulls] = useState(0);
  const report = useResource(`leak-report:${userId}:${week ?? 'current'}`, (signal) => getLeakReport(week, signal), revision.bets);
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  const data = report.data;
  const refresh = () => {
    report.reload();
    setPulls((n) => n + 1);
  };
  return (
    <Screen refreshing={report.refreshing} onRefresh={refresh}>
      <Txt variant="secondary" tone="muted">
        What your bets cost beyond the vig in one week: what you paid above the best price at your books, your results, and your prices against the best close. Computed from your own bets and the price archive.
      </Txt>
      {report.status === 'loading' ? (
        <SkeletonCards label="Loading your Leak Report" />
      ) : report.error instanceof ApiError && report.error.status === 403 ? (
        <Notice
          title="Not included in your plan"
          text={`Your plan does not include this week or view of the Leak Report${requiredPlan(report.error.details) ? `; the ${requiredPlan(report.error.details)} plan does` : ''}.`}
        />
      ) : report.status === 'error' || !data ? (
        <ErrorState error={report.error} onRetry={report.reload} />
      ) : data.suppressed ? (
        <Notice title="Paused" text={data.note ?? undefined} />
      ) : (
        <>
          <Txt variant="title" accessibilityRole="header">{`Week ${data.week}`}</Txt>
          <Txt variant="caption" tone="muted">
            {`As of ${formatStart(data.as_of)}. ${data.data_mode === 'synthetic' ? 'Synthetic data. ' : ''}${data.complete ? 'The week has ended.' : 'The week is still running.'}`}
          </Txt>
          <View style={styles.row}>
            {data.previous_week ? <Button label={`Previous week (${data.previous_week})`} variant="ghost" compact onPress={() => setWeek(data.previous_week ?? null)} /> : null}
            {data.next_week ? <Button label={`Next week (${data.next_week})`} variant="ghost" compact onPress={() => setWeek(data.next_week ?? null)} /> : null}
          </View>
          <Headline report={data} />
          {mayUse(entitlements.data, 'leak_report.breakdown') ? <BreakdownPanels userId={userId} week={data.week} revision={revision.bets + pulls} /> : null}
        </>
      )}
    </Screen>
  );
}

/** `GET /v1/leak-report`, behind the `leak_report` and `snapshot_archive` flags: while either is off this says so and makes no call. */
export function LeakReportScreen() {
  const leakFlag = useFlag('leak_report');
  const archiveFlag = useFlag('snapshot_archive');
  const session = useSession();
  if (!leakFlag || !archiveFlag) {
    return (
      <Screen>
        <EmptyState title="Leak Report" body="The Leak Report is not available." />
      </Screen>
    );
  }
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
        <EmptyState title="Log in to see your Leak Report" body="The report is computed from the bets you track, and is private to your account.">
          <Button label="Log in" variant="secondary" onPress={openLogin} />
        </EmptyState>
      </Screen>
    );
  }
  return <SignedIn userId={session.user.id} />;
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  list: { gap: space[1] },
  row: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space[2] },
});
