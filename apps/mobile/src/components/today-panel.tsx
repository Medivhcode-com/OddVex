import { Link, useRouter } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import type { League, Today, TodayCard } from '@/api/types';
import { GameCard } from '@/components/game-card';
import { Price } from '@/components/price';
import { Button, Panel, SkeletonCards } from '@/components/states';
import { Txt } from '@/components/text';
import type { Resource } from '@/hooks/use-resource';
import { space } from '@/theme';
import { formatMoney, formatStart } from '@/utils/format';
import { appRoute } from '@/utils/routes';

function leagueName(leagues: readonly League[], key: string): string {
  return leagues.find((league) => league.key === key)?.name ?? key.toUpperCase();
}

/** "N more" lines for what did not fit on the screen. */
export function moreLines(more: Today['more']): string[] {
  const lines: string[] = [];
  if (more.settlements > 0) lines.push(`${more.settlements} more in the tracker`);
  if (more.watchlist > 0) lines.push(`${more.watchlist} more followed ${more.watchlist === 1 ? 'game' : 'games'}`);
  if (more.alerts > 0) lines.push(`${more.alerts} more ${more.alerts === 1 ? 'alert' : 'alerts'} reached`);
  return lines;
}

/**
 * Today (F04): the cards the API built, in its order, or the plain sentence when nothing needs attention.
 * Every number comes from the API (the bet as the tracker returns it, the game as the watchlist returns it).
 */
export function TodayPanel({ today, leagues }: { today: Resource<Today>; leagues: readonly League[] }) {
  return (
    <View style={styles.panel}>
      <Txt variant="heading" accessibilityRole="header">
        Today
      </Txt>
      {today.status === 'loading' ? (
        <SkeletonCards label="Loading Today" count={1} />
      ) : today.status === 'error' || !today.data ? (
        <Panel>
          <View style={styles.error} accessibilityRole="alert">
            <Txt variant="secondary" tone="muted">
              OddVex can&apos;t reach its data service, so Today did not load.
            </Txt>
            <Button label="Try again" variant="secondary" accessibilityLabel="Try loading Today again" onPress={today.reload} />
          </View>
        </Panel>
      ) : (
        <TodayCards data={today.data} leagues={leagues} />
      )}
    </View>
  );
}

export function TodayCards({ data, leagues }: { data: Today; leagues: readonly League[] }) {
  const lines = moreLines(data.more);
  return (
    <>
      {data.message ? (
        <Panel>
          <View style={styles.card}>
            <Txt weight="semibold">{data.message}</Txt>
            <Txt variant="secondary" tone="muted">
              Open bets, followed games starting soon and alerts you set show up here.
            </Txt>
          </View>
        </Panel>
      ) : null}
      {data.cards.map((card) => (
        <Card key={card.id} card={card} leagues={leagues} />
      ))}
      {lines.map((line) => (
        <Txt key={line} variant="secondary" tone="muted">
          {line}
        </Txt>
      ))}
      <Txt variant="caption" tone="muted">
        Updated {formatStart(data.as_of)}
      </Txt>
    </>
  );
}

function Card({ card, leagues }: { card: TodayCard; leagues: readonly League[] }) {
  const router = useRouter();
  const route = appRoute(card.href);
  return (
    <Panel>
      <View style={styles.card}>
        <Txt weight="semibold" accessibilityRole="header">
          {card.title}
        </Txt>
        <Txt variant="secondary" tone="muted">
          {card.body}
        </Txt>
        <Detail card={card} leagues={leagues} />
        {card.kind !== 'watchlist_game' && route ? (
          <Button
            label="Open"
            variant="ghost"
            compact
            accessibilityLabel={`Open: ${card.title}`}
            onPress={() => router.push(route)}
          />
        ) : null}
      </View>
    </Panel>
  );
}

function Detail({ card, leagues }: { card: TodayCard; leagues: readonly League[] }) {
  switch (card.kind) {
    case 'settlement': {
      const { bet } = card;
      const first = bet.legs[0]?.selection ?? '';
      const others = bet.legs.length - 1;
      return (
        <View style={styles.rows}>
          <Txt variant="secondary">{others > 0 ? `${first} and ${others} more ${others === 1 ? 'leg' : 'legs'}` : first}</Txt>
          <Txt variant="secondary" tone="muted">
            {bet.sportsbook}, {formatMoney(bet.stake)} at <Price price={bet.combined_price} />
          </Txt>
        </View>
      );
    }
    case 'open_bets':
      return (
        <Txt variant="secondary">
          {card.count} open
          {card.checked < card.count ? `. OddVex checked your ${card.checked} oldest open bets.` : ''}
        </Txt>
      );
    case 'watchlist_game':
      return (
        <Link href={{ pathname: '/event/[id]', params: { id: card.event.id } }} asChild>
          <GameCard event={card.event} leagueName={leagueName(leagues, card.event.league)} />
        </Link>
      );
    case 'alert_reached':
      return (
        <Txt variant="secondary">
          {card.alert.label}. Reached {formatStart(card.alert.triggered_at)}.
        </Txt>
      );
    default:
      return null;
  }
}

const styles = StyleSheet.create({
  panel: { gap: space[3] },
  card: { gap: space[2], padding: space[4] },
  rows: { gap: space[1] },
  error: { gap: space[3], padding: space[4] },
});
