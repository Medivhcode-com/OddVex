import { useRouter } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { describeError, getBets, getBetSummary, getBetTags, getEntitlements, getLeagues, getSyncConnections, getSyncProviders } from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { Bet, BetTag, League } from '@/api/types';
import { AutoSettleButton } from '@/components/auto-settle';
import { BetCard } from '@/components/bet-card';
import { FilterChips } from '@/components/choice';
import { ExplainExempt, ExplainRoot, ExplainScope, ExplainStat, useExplainEnabled } from '@/components/explain';
import { HelpLine } from '@/components/help-link';
import { StakeReminderNotice } from '@/components/notification-settings';
import { Screen } from '@/components/screen';
import { carriesDollars, DollarCaption } from '@/components/dollar-amounts';
import { Button, EmptyState, ErrorState, Notice, Panel, PanelHeading, SkeletonCards, StatGrid } from '@/components/states';
import { LeakReportEntry } from '@/components/leak-report-entry';
import { SyncInboxEntry } from '@/components/sync-inbox-entry';
import { SyncPanel } from '@/components/sync-panel';
import { Txt } from '@/components/text';
import { useNow } from '@/hooks/use-now';
import { useStakeReminder } from '@/hooks/use-notifications';
import { useResource } from '@/hooks/use-resource';
import { useSettledBets } from '@/hooks/use-settled-bets';
import { useFlag } from '@/providers/flags';
import { openLogin, useSession } from '@/providers/session';
import { leagueLabel } from '@/screens/games';
import { space } from '@/theme';
import { betTagKey, betTagQuery, PRIVACY_NOTE } from '@/utils/bet-tags';
import { formatMoney, formatPercent, formatSignedPercent } from '@/utils/format';

/** Open bets are read in one request of their own, at the API's largest `limit`, so none falls outside it. */
const OPEN_LIMIT = 1000;

function SignedOut() {
  const router = useRouter();
  return (
    <Screen>
      <Txt variant="secondary" tone="muted">
        Log bets in any odds format, settle them, and see profit, ROI and closing line value.
      </Txt>
      <EmptyState
        title="Log in to track your bets"
        body="Your bets are private to your account. You can delete them, and your account, at any time.">
        <View style={styles.row}>
          <Button label="Create an account" onPress={() => router.push('/signup')} />
          <Button label="Log in" variant="secondary" onPress={openLogin} />
        </View>
      </EmptyState>
      <HelpLine />
    </Screen>
  );
}

function BetList({
  bets,
  leagues,
  onChanged,
  tags,
}: {
  bets: readonly Bet[];
  leagues: readonly League[];
  onChanged: () => void;
  /** The account's tags while bet tags (F15) are on; undefined otherwise. */
  tags?: readonly BetTag[];
}) {
  return (
    <>
      {bets.map((bet) => {
        const league = bet.legs[0]?.league;
        return (
          <BetCard
            // A fresh card after every change, so its form fields start from the saved values.
            key={`${bet.id}-${bet.status}-${bet.updated_at}`}
            bet={bet}
            leagueName={league ? leagueLabel(leagues, league) : undefined}
            onChanged={onChanged}
            tags={tags}
          />
        );
      })}
    </>
  );
}

function SectionTitle({ title, detail }: { title: string; detail: string }) {
  return (
    <View style={styles.section} accessibilityRole="header">
      <Txt variant="heading">{title}</Txt>
      <ExplainExempt reason="count">
        <Txt variant="caption" tone="muted">
          {detail}
        </Txt>
      </ExplainExempt>
    </View>
  );
}

function SignedIn({ userId }: { userId: string }) {
  const router = useRouter();
  const now = useNow();
  const { revision, changed } = useSession();
  const analyticsOn = useFlag('tracker_analytics');
  const checkOn = useFlag('check_my_bet');
  const inboxOn = useFlag('sync_inbox');
  const leakFlag = useFlag('leak_report');
  const archiveFlag = useFlag('snapshot_archive');
  const leakOn = leakFlag && archiveFlag;
  // F05: the records pack's entry point, with its flag on and the server's "yes". No request while the flag is off.
  const recordsOn = useFlag('records_pack');
  const recordsAccess = useResource(`records-entitlements:${userId}:${recordsOn}`, (signal) =>
    recordsOn ? getEntitlements(signal) : Promise.resolve(null),
  );
  const recordsLink = recordsOn && mayUse(recordsAccess.data, 'records_pack');
  // Bet tags (F15): while the flag is off nothing below asks for tags and the bet reads are exactly as before.
  // On, the tags are read only when the server says this account may use them (`mayUse`, fail closed), and the
  // bet reads ask for them only once the list came back: a plan without tags, or a list that cannot be read, leaves
  // the tracker as it is without tags instead of failing.
  const tagsOn = useFlag('bet_tags');
  const [picked, setPicked] = useState<string | null>(null);
  const tagAccess = useResource(`entitlements:${userId}:bet_tags:${tagsOn}`, (signal) => (tagsOn ? getEntitlements(signal) : Promise.resolve(null)));
  const tagsAllowed = tagsOn && mayUse(tagAccess.data, 'bet_tags');
  const betTags = useResource(
    `bet-tags:${userId}:${tagsAllowed}`,
    (signal) => (tagsAllowed ? getBetTags(signal) : Promise.resolve(null)),
    revision.bets,
  );
  const tagList = tagsAllowed ? betTags.data?.tags : undefined;
  // A tag deleted elsewhere stops filtering instead of asking for a tag the API no longer has.
  const tag = picked !== null && tagList?.some((one) => one.id === picked) ? picked : null;
  const tagQuery = betTagQuery(tagList !== undefined, tag);
  const summary = useResource(`bet-summary:${userId}`, getBetSummary, revision.bets);
  const openBets = useResource(
    `bets-open:${userId}${betTagKey(tagQuery)}`,
    (signal) => getBets({ status: 'pending', limit: OPEN_LIMIT, ...tagQuery }, signal),
    revision.bets,
  );
  const settledBets = useSettledBets(userId, revision.bets, tagQuery);
  const leagues = useResource('leagues', getLeagues);
  const providers = useResource(`sync-providers:${userId}`, getSyncProviders);
  const connections = useResource(`sync-connections:${userId}`, getSyncConnections, revision.bets);
  // Extra to the tracker: if it fails to load, the tracker simply shows no reminder notice.
  const reminder = useStakeReminder(userId);

  const onChanged = () => changed('bets');
  const refresh = () => {
    summary.reload();
    openBets.reload();
    settledBets.reload();
    connections.reload();
    reminder.reload();
    if (tagsAllowed) betTags.reload();
    if (leagues.status === 'error') leagues.reload();
    if (providers.status === 'error') providers.reload();
  };

  const lists = [openBets, settledBets, summary];
  const failed = lists.find((list) => list.status === 'error')?.error;
  const loading = lists.some((list) => list.status === 'loading');
  const open = openBets.data ?? [];
  const settled = settledBets.bets;
  const totals = summary.data?.totals;
  // The counts are the summary's: the lists hold only what has been loaded so far.
  const openCount = totals?.pending_count ?? open.length;
  const settledCount = totals?.settled_count ?? settled.length;
  // A full page with nothing behind it (exactly 50 settled bets, say) offers no "Show more".
  // With a tag picked the summary's counts are not the list's: only "Show more" while a page came back full.
  const moreSettled = settledBets.hasMore && (tag !== null || !totals || settled.length < settledCount);
  const leagueList = leagues.data ?? [];
  const explain = useExplainEnabled();

  return (
    <Screen refreshing={lists.some((list) => list.refreshing)} onRefresh={refresh}>
      <ExplainRoot state={explain}>
      {reminder.data ? (
        // The week's total is an SQL sum P0.2 left outside its records for F23: no explanation yet.
        <ExplainExempt reason="outside" item="F23">
          <StakeReminderNotice reminder={reminder.data} />
        </ExplainExempt>
      ) : null}
      <Txt variant="secondary" tone="muted">
        Results you enter yourself are self-reported. Past results don&apos;t predict future ones.
      </Txt>
      <HelpLine />

      {failed !== undefined ? (
        <ErrorState error={failed} onRetry={refresh} />
      ) : loading ? (
        <SkeletonCards label="Loading your bets" />
      ) : (
        <>
          {lists.some((list) => list.error !== undefined) ? (
            <Notice text="Couldn't refresh. Showing the last results loaded." />
          ) : null}
          <DollarCaption shown={carriesDollars(open) || carriesDollars(settled)} />

          {totals ? (
            <ExplainScope carrier="summary" source={{ kind: 'summary' }}>
            <Panel>
              <View style={styles.block}>
                <ExplainExempt reason="count">
                  <PanelHeading title="Performance" description={`${totals.settled_count} settled ${totals.settled_count === 1 ? 'bet' : 'bets'}`} />
                </ExplainExempt>
                <StatGrid>
                  <ExplainStat
                    label="Profit"
                    figures={[{ path: 'totals.profit', shown: totals.profit, text: formatMoney(totals.profit, { signed: true }), label: 'Profit' }]}
                    tone={totals.profit > 0 ? 'accent' : totals.profit < 0 ? 'error' : undefined}
                  />
                  <ExplainStat
                    label="ROI"
                    figures={[{ path: 'totals.roi', shown: totals.roi, text: formatPercent(totals.roi), label: 'ROI' }]}
                    hint={{ figure: { path: 'totals.staked', shown: totals.staked, text: formatMoney(totals.staked), label: 'Staked' }, words: 'staked' }}
                  />
                  <ExplainStat
                    label="Record"
                    figures={[
                      { path: 'totals.wins', shown: totals.wins, text: String(totals.wins), label: 'Won' },
                      { path: 'totals.losses', shown: totals.losses, text: String(totals.losses), label: 'Lost' },
                      { path: 'totals.pushes', shown: totals.pushes, text: String(totals.pushes), label: 'Push' },
                    ]}
                    hint={{ words: 'Won, lost, push' }}
                  />
                  <ExplainStat
                    label="Closing line value"
                    figures={[{ path: 'totals.avg_clv', shown: totals.avg_clv, text: formatSignedPercent(totals.avg_clv), label: 'Closing line value' }]}
                    hint={{ words: 'Average, where a closing price was recorded' }}
                  />
                  <ExplainStat
                    label="Open bets"
                    figures={[{ path: 'totals.pending_count', shown: totals.pending_count, text: String(totals.pending_count), label: 'Open bets' }]}
                    hint={{
                      figure: { path: 'totals.pending_exposure', shown: totals.pending_exposure, text: formatMoney(totals.pending_exposure), label: 'At risk' },
                      words: 'at risk',
                    }}
                  />
                </StatGrid>
              </View>
            </Panel>
            </ExplainScope>
          ) : null}

          {analyticsOn ? (
            <Panel>
              <View style={styles.block}>
                <PanelHeading title="Analytics" description="Your settled bets by odds, weekday and month, with runs, stake sizes and closing line value." />
                <Button label="Open analytics" variant="secondary" onPress={() => router.push('/analytics')} />
              </View>
            </Panel>
          ) : null}

          {inboxOn ? <SyncInboxEntry userId={userId} /> : null}
          {leakOn ? <LeakReportEntry userId={userId} /> : null}
          {recordsLink ? (
            <Panel>
              <View style={styles.block}>
                <PanelHeading title="Records and tax" description="Winnings and losses by tax year, sportsbook and day, compared with statements you import." />
                <Button label="Open records" variant="secondary" onPress={() => router.push('/records')} />
              </View>
            </Panel>
          ) : null}

          {tagList ? (
            <Panel>
              <View style={styles.block}>
                <PanelHeading title="Bet tags" description={PRIVACY_NOTE} />
                <Button label="Manage tags" variant="secondary" onPress={() => router.push('/tags')} />
              </View>
            </Panel>
          ) : null}
          {tagList && tagList.length ? (
            <FilterChips
              label="Show bets tagged"
              allLabel="All bets"
              options={tagList.map((one) => ({ value: one.id, label: one.name }))}
              value={tag}
              onChange={setPicked}
            />
          ) : null}

          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Log a bet" description="OddVex records the bet. It does not place it." />
              <Button label="Log a bet" onPress={() => router.push('/log-bet')} />
              {checkOn ? <Button label="Check a bet slip" variant="secondary" onPress={() => router.push('/check')} /> : null}
            </View>
          </Panel>

          <SectionTitle
            title="Open bets"
            // Only an account with more open bets than one request can carry sees the longer wording.
            detail={
              tag !== null
                ? `${open.length} open with this tag`
                : open.length >= OPEN_LIMIT && open.length < openCount
                  ? `Showing ${open.length} of ${openCount} open, most recently placed first`
                  : `${openCount} open`
            }
          />
          {open.length === 0 ? (
            <EmptyState title={tag !== null ? 'No open bets with this tag' : 'No open bets'} body="Bets you log appear here until you settle them." />
          ) : (
            <>
              <AutoSettleButton onSettled={onChanged} />
              <BetList bets={open} leagues={leagueList} onChanged={onChanged} tags={tagList} />
            </>
          )}

          <SectionTitle
            title="Settled bets"
            detail={
              tag !== null
                ? `Showing ${settled.length} with this tag, most recently placed first`
                : moreSettled
                  ? `Showing ${settled.length} of ${settledCount}, most recently placed first`
                  : `${settledCount} settled, most recently placed first`
            }
          />
          {settled.length === 0 ? (
            <EmptyState
              title={tag !== null ? 'No settled bets with this tag' : 'Nothing settled yet'}
              body="Settle an open bet to start building your record."
            />
          ) : (
            <BetList bets={settled} leagues={leagueList} onChanged={onChanged} tags={tagList} />
          )}
          {settledBets.moreError !== undefined ? (
            <Notice tone="error" text={describeError(settledBets.moreError, "Couldn't load more bets. Try again.")} />
          ) : null}
          {moreSettled ? (
            <Button
              label={settledBets.loadingMore ? 'Loading more' : 'Show more'}
              variant="secondary"
              disabled={settledBets.loadingMore}
              accessibilityLabel={settledBets.loadingMore ? 'Loading more settled bets' : 'Show more settled bets'}
              onPress={settledBets.showMore}
            />
          ) : null}

          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Sportsbook sync" description="Import bets from a connected account without typing them in." />
              {providers.status === 'error' || connections.status === 'error' ? (
                <Txt variant="secondary" tone="muted">
                  Sync is unavailable right now. Pull down to try again.
                </Txt>
              ) : providers.data && connections.data ? (
                <SyncPanel providers={providers.data} connections={connections.data} now={now} onChanged={onChanged} />
              ) : (
                <Txt variant="secondary" tone="muted">
                  Loading connections.
                </Txt>
              )}
            </View>
          </Panel>
        </>
      )}
      </ExplainRoot>
    </Screen>
  );
}

export function TrackerScreen() {
  const session = useSession();
  if (session.status === 'loading') {
    return (
      <Screen>
        <HelpLine />
        <SkeletonCards label="Checking your account" count={2} />
      </Screen>
    );
  }
  if (!session.user) return <SignedOut />;
  return <SignedIn userId={session.user.id} />;
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  row: { flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'center', gap: space[3] },
  section: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', paddingTop: space[2] },
});
