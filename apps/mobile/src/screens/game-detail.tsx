import { Stack } from 'expo-router';
import { useState } from 'react';
import { RefreshControl, ScrollView, StyleSheet, View } from 'react-native';

import { getEvent, getEventOdds } from '@/api/client';
import type { Provenance } from '@/api/explain';
import { MARKETS, type EventSummary, type Market, type OddsComparison } from '@/api/types';
import { AlertForm } from '@/components/alert-form';
import { Segmented } from '@/components/choice';
import { ExplainBanner, ExplainExempt, ExplainRoot, ExplainScope, Explainable, useExplainState } from '@/components/explain';
import { EventStatus } from '@/components/game-card';
import { carriesDollars, DollarCaption } from '@/components/dollar-amounts';
import { ConsensusRow, OddsRow, type OddsColumn } from '@/components/odds-row';
import { QuickBet, quickBetOptions } from '@/components/quick-bet';
import { SharePick } from '@/components/share-pick';
import { Button, ErrorState, Notice, Panel, PanelHeading, SkeletonCards } from '@/components/states';
import { Num, Txt } from '@/components/text';
import { useNow } from '@/hooks/use-now';
import { useResource } from '@/hooks/use-resource';
import { useTheme } from '@/hooks/use-theme';
import { useRememberResearch } from '@/hooks/use-today';
import { useWatchlist, watchId } from '@/hooks/use-watchlist';
import { WatchButton } from '@/components/watch-button';
import { openLogin, useSession } from '@/providers/session';
import { fontSize, space } from '@/theme';
import { formatAge } from '@/utils/format';

/** Outcome columns come from the consensus when there is one, otherwise from the first book with prices. */
export function oddsColumns(odds: OddsComparison): OddsColumn[] {
  if (odds.consensus.outcomes.length) return odds.consensus.outcomes.map(({ key, name }) => ({ key, name }));
  const first = odds.books.find((book) => book.outcomes.length);
  return first ? first.outcomes.map(({ key, name }) => ({ key, name })) : [];
}

function Scoreboard({ event }: { event: EventSummary }) {
  const sides = [
    { team: event.away_team, score: event.score?.away, role: 'Away' },
    { team: event.home_team, score: event.score?.home, role: 'Home' },
  ];
  return (
    <Panel>
      <View style={styles.scoreboard}>
        <EventStatus event={event} />
        {sides.map(({ team, score, role }) => (
          <View key={role} style={styles.teamRow}>
            <View style={styles.teamName}>
              <Txt weight="semibold">{team.name}</Txt>
              <Txt variant="caption" tone="muted">
                {role}
              </Txt>
            </View>
            {score !== undefined ? (
              <Explainable path={`score.${role.toLowerCase()}`} shown={score} label={`${team.name} score`} text={String(score)}>
                <Num size={fontSize.title}>{score}</Num>
              </Explainable>
            ) : null}
          </View>
        ))}
      </View>
    </Panel>
  );
}

function OddsBoard({ odds, now }: { odds: OddsComparison; now: Date }) {
  const columns = oddsColumns(odds);
  if (columns.length === 0) {
    return (
      <Txt variant="secondary" tone="muted" style={styles.none}>
        No sportsbook is offering this market right now.
      </Txt>
    );
  }
  const holds = new Map(odds.holds.map((hold, index) => [hold.sportsbook_key, { hold: hold.hold, index }]));
  const open = odds.books.filter((book) => book.status === 'open').length;
  return (
    <View>
      <ExplainExempt reason="count">
        <Txt variant="caption" tone="muted" style={styles.summary}>
          {open} of {odds.books.length} sportsbooks open. Prices as of {formatAge(odds.as_of, now)}.
        </Txt>
      </ExplainExempt>
      <DollarCaption shown={carriesDollars(odds.books) || carriesDollars(odds.consensus)} />
      {odds.books.map((book, bookIndex) => (
        <OddsRow
          key={book.sportsbook.key}
          book={book}
          market={odds.market}
          columns={columns}
          hold={holds.get(book.sportsbook.key)?.hold}
          holdIndex={holds.get(book.sportsbook.key)?.index}
          bookIndex={bookIndex}
          now={now}
        />
      ))}
      {odds.consensus.outcomes.length ? (
        <ConsensusRow outcomes={odds.consensus.outcomes} booksUsed={odds.consensus.books_used} />
      ) : null}
    </View>
  );
}

/** Follow toggles for the game and both teams. */
function Following({ event }: { event: EventSummary }) {
  const watchlist = useWatchlist();
  return (
    <View style={styles.follow}>
      <WatchButton kind="event" refId={event.id} name="this game" itemId={watchId(watchlist.data, 'event', event.id)} />
      <WatchButton kind="team" refId={event.away_team.id} name={event.away_team.name} itemId={watchId(watchlist.data, 'team', event.away_team.id)} />
      <WatchButton kind="team" refId={event.home_team.id} name={event.home_team.name} itemId={watchId(watchlist.data, 'team', event.home_team.id)} />
    </View>
  );
}

/** "Track a bet on this game": the quick-bet form when logged in, a prompt to log in otherwise. */
function TrackBet({ event, odds }: { event: EventSummary; odds: OddsComparison }) {
  const session = useSession();
  const options = quickBetOptions(odds);
  if (event.status === 'final' || options.length === 0) return null;
  return (
    <Panel>
      <View style={styles.scoreboard}>
        <PanelHeading title="Track a bet on this game" description="OddVex records the bet. It does not place it." />
        {session.user ? (
          <QuickBet key={odds.market} event={event} market={odds.market} options={options} onSaved={() => session.changed('bets')} />
        ) : (
          <>
            <Txt variant="secondary" tone="muted">
              Log in to add this game to your tracker.
            </Txt>
            <Button label="Log in" variant="secondary" accessibilityLabel="Log in to track a bet" onPress={openLogin} />
          </>
        )}
      </View>
    </Panel>
  );
}

/** "Set an alert" on a game that is not over: the alert form when logged in, a prompt to log in otherwise. */
function SetAlert({ event, odds }: { event: EventSummary; odds: OddsComparison }) {
  const session = useSession();
  if (event.status === 'final') return null;
  return (
    <Panel>
      <View style={styles.scoreboard}>
        <PanelHeading title="Set an alert" description="Get a notification in the app when a price, a line or this game changes." />
        {session.user ? (
          <AlertForm event={event} odds={odds} />
        ) : (
          <>
            <Txt variant="secondary" tone="muted">
              Log in to set an alert for this game.
            </Txt>
            <Button label="Log in" variant="secondary" accessibilityLabel="Log in to set an alert" onPress={openLogin} />
          </>
        )}
      </View>
    </Panel>
  );
}

function startingMarket(value: string | undefined): Market {
  return MARKETS.find((item) => item.value === value)?.value ?? 'moneyline';
}

/** `initialMarket` comes from a link such as a notification's `?market=spread`; anything else opens on moneyline. */
export function GameDetailScreen({ eventId, initialMarket }: { eventId: string; initialMarket?: string }) {
  const theme = useTheme();
  const now = useNow();
  const [market, setMarket] = useState<Market>(() => startingMarket(initialMarket));
  const explain = useExplainState();
  // Explanation mode reloads the screen's own requests with `provenance=true` (a new key), so the numbers on screen
  // are the numbers explained.
  const mode = explain.explaining ? `:explain:${explain.revision}` : '';
  const provenance = { provenance: explain.explaining };
  const event = useResource(`event:${eventId}${mode}`, (signal) => getEvent(eventId, signal, provenance));
  const odds = useResource(`odds:${eventId}:${market}${mode}`, (signal) => getEventOdds(eventId, market, signal, provenance));
  const record = (value: { provenance?: Provenance | null } | undefined) =>
    explain.explaining && value?.provenance ? ({ kind: 'record', provenance: value.provenance } as const) : null;
  // Today (F04): remembered on this device for its "Pick up where you left off" card, only while its flag is on.
  useRememberResearch(event.data ? `event:${eventId}` : null);

  const summary = event.data ?? odds.data?.event;
  const offered = event.data?.available_markets ?? [];
  const markets = MARKETS.filter((item) => offered.length === 0 || offered.includes(item.value) || item.value === market);

  const refresh = () => {
    odds.reload();
    event.reload();
  };

  return (
    <ScrollView
      style={{ backgroundColor: theme.bg }}
      contentContainerStyle={styles.content}
      contentInsetAdjustmentBehavior="automatic"
      automaticallyAdjustKeyboardInsets
      keyboardShouldPersistTaps="handled"
      refreshControl={
        <RefreshControl refreshing={odds.refreshing || event.refreshing} onRefresh={refresh} tintColor={theme.muted} />
      }>
      <Stack.Screen
        options={{ title: summary ? `${summary.away_team.abbreviation} at ${summary.home_team.abbreviation}` : 'Game' }}
      />

      <ExplainRoot state={explain}>
      <ExplainBanner asOf={odds.data?.as_of} />
      {summary ? (
        <ExplainScope
          carrier={event.data ? `event:${eventId}` : `odds:${eventId}:${market}/event:${eventId}`}
          source={record(event.data ?? odds.data?.event)}>
          <Scoreboard event={summary} />
        </ExplainScope>
      ) : null}
      {summary ? <Following event={summary} /> : null}
      {summary?.status === 'final' ? (
        <Notice tone="neutral" title="This game is over" text="Its markets are closed, so there are no current prices." />
      ) : null}

      <Segmented label="Market" options={markets} value={market} onChange={setMarket} />

      {odds.status === 'loading' ? (
        <SkeletonCards label="Loading prices" />
      ) : odds.status === 'error' ? (
        <ErrorState error={odds.error} onRetry={refresh} />
      ) : odds.data ? (
        <>
          {odds.error !== undefined ? <Notice text="Couldn't refresh. Showing the last prices loaded." /> : null}
          <Panel>
            <ExplainScope carrier={`odds:${eventId}:${market}`} source={record(odds.data)}>
              <OddsBoard odds={odds.data} now={now} />
            </ExplainScope>
          </Panel>
          <Txt variant="caption" tone="muted">
            Stale and suspended prices are excluded from the best price and from the consensus. Hold is the
            sportsbook&apos;s margin on this market. Implied probability includes that margin; no-vig consensus removes
            it.
          </Txt>
          {summary ? <TrackBet event={summary} odds={odds.data} /> : null}
          {summary ? <SharePick event={summary} odds={odds.data} /> : null}
          {summary ? <SetAlert event={summary} odds={odds.data} /> : null}
        </>
      ) : null}
      </ExplainRoot>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  content: { padding: space[4], paddingBottom: space[8], gap: space[4] },
  scoreboard: { gap: space[3] },
  teamRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: space[3] },
  teamName: { flex: 1, gap: 2 },
  summary: { paddingBottom: space[3] },
  follow: { flexDirection: 'row', flexWrap: 'wrap', gap: space[2] },
  none: { textAlign: 'center', paddingVertical: space[6] },
});
