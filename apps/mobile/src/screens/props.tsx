import { Link } from 'expo-router';
import { useState } from 'react';
import { FlatList, Pressable, RefreshControl, StyleSheet, View } from 'react-native';

import { getLeagues, getProps } from '@/api/client';
import { earliestAsOf, type Provenance } from '@/api/explain';
import type { BestSide, PropBoardRow } from '@/api/types';
import { FilterChips } from '@/components/choice';
import { carriesDollars, DollarAmounts, DollarCaption } from '@/components/dollar-amounts';
import {
  ExplainBanner,
  ExplainExempt,
  ExplainRoot,
  ExplainScope,
  Explainable,
  useExplainOn,
  useExplainState,
} from '@/components/explain';
import { Price } from '@/components/price';
import { EmptyState, ErrorState, Notice, SkeletonCards } from '@/components/states';
import { Num, Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useTheme } from '@/hooks/use-theme';
import { useOddsFormat } from '@/providers/odds-format';
import { leagueLabel } from '@/screens/games';
import { fontSize, radius, space, touchTarget } from '@/theme';
import { dollarSentence } from '@/utils/dollars';
import { formatLine, formatPercent, formatPrice, titleCase, type OddsFormat } from '@/utils/format';

/** "5 of 10" from the API's counts; nothing is recomputed. */
function overRate(row: PropBoardRow): { text: string; spoken: string } {
  if (row.l10_hit_rate === null || row.l10_hit_rate === undefined) {
    return { text: 'Not enough games', spoken: 'over rate: not enough games' };
  }
  const rate = formatPercent(row.l10_hit_rate, 0);
  return { text: `${rate} (n=${row.l10_sample})`, spoken: `over in ${rate} of the last ${row.l10_sample} games` };
}

function bestSpoken(side: 'over' | 'under', best: BestSide, format: OddsFormat): string {
  if (!best) return `no ${side} open`;
  const dollars = dollarSentence(best.dollars);
  return `best ${side} ${formatPrice(best.price, format)} at ${best.sportsbook.name}${dollars ? `, ${dollars}` : ''}`;
}

function Best({ label, best, path, player }: { label: string; best: BestSide; path: string; player: string }) {
  const { format } = useOddsFormat();
  return (
    <View style={styles.best}>
      <Txt variant="caption" tone="muted">
        {label}
      </Txt>
      {best ? (
        <>
          <Explainable path={path} shown={best.price} label={`${player}, ${label.toLowerCase()}`} text={formatPrice(best.price, format)}>
            <Price price={best.price} />
          </Explainable>
          <Txt variant="caption" tone="muted" numberOfLines={1}>
            {best.sportsbook.name}
          </Txt>
          <DollarAmounts dollars={best.dollars} />
        </>
      ) : (
        <Txt variant="caption" tone="muted">
          None open
        </Txt>
      )}
    </View>
  );
}

/** One posted prop: player, stat, consensus line, best over and under with their books, last-10 over rate. */
export function PropCard({ row, ...pressable }: { row: PropBoardRow } & Omit<React.ComponentProps<typeof Pressable>, 'children' | 'style'>) {
  const theme = useTheme();
  const { format } = useOddsFormat();
  // With explanations on, each figure is its own button, so the card is not read as one element.
  const on = useExplainOn();
  const rate = overRate(row);
  const stat = titleCase(row.market);
  const line = formatLine(row.consensus_line) || 'n/a';
  const game = `${row.event.away_team.abbreviation} at ${row.event.home_team.abbreviation}`;
  const label = [
    row.player.name,
    game,
    `${stat}, consensus line ${line}`,
    bestSpoken('over', row.best_over, format),
    bestSpoken('under', row.best_under, format),
    rate.spoken,
  ].join('. ');

  return (
    <Pressable
      accessible={!on}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint="Opens the prop analyzer for this player"
      {...pressable}
      style={({ pressed }) => [styles.card, { backgroundColor: theme.surface, borderColor: pressed ? theme.borderStrong : theme.border }]}>
      <View style={styles.top}>
        <View style={styles.grow}>
          <Txt weight="semibold">{row.player.name}</Txt>
          <Txt variant="caption" tone="muted">
            {game}
          </Txt>
        </View>
        <View style={styles.lineBox}>
          <Txt variant="caption" tone="muted">
            {stat}
          </Txt>
          {row.consensus_line === null || row.consensus_line === undefined ? (
            <Num size={fontSize.score} weight="semibold">
              {line}
            </Num>
          ) : (
            <Explainable path="consensus_line" shown={row.consensus_line} label={`${row.player.name} consensus line`} text={line}>
              <Num size={fontSize.score} weight="semibold">
                {line}
              </Num>
            </Explainable>
          )}
        </View>
      </View>
      <View style={styles.sides}>
        <Best label="Best over" best={row.best_over} path="best_over.price" player={row.player.name} />
        <Best label="Best under" best={row.best_under} path="best_under.price" player={row.player.name} />
        <View style={styles.best}>
          {/* "last 10" names the window the API counts over: an echo of how the figure is defined. */}
          <ExplainExempt reason="echo">
            <Txt variant="caption" tone="muted">
              Over rate, last 10
            </Txt>
          </ExplainExempt>
          {on && row.l10_hit_rate !== null && row.l10_hit_rate !== undefined ? (
            <View style={styles.inline}>
              <Explainable
                path="l10_hit_rate"
                shown={row.l10_hit_rate}
                label={`${row.player.name} over rate, last 10`}
                text={formatPercent(row.l10_hit_rate, 0)}>
                <Num size={fontSize.secondary}>{formatPercent(row.l10_hit_rate, 0)}</Num>
              </Explainable>
              <Num size={fontSize.secondary}>(n=</Num>
              <Explainable path="l10_sample" shown={row.l10_sample} label={`${row.player.name} games counted`} text={String(row.l10_sample)}>
                <Num size={fontSize.secondary}>{String(row.l10_sample)}</Num>
              </Explainable>
              <Num size={fontSize.secondary}>)</Num>
            </View>
          ) : (
            <Num size={fontSize.secondary}>{rate.text}</Num>
          )}
        </View>
      </View>
    </Pressable>
  );
}

export function PropsScreen() {
  const theme = useTheme();
  const [league, setLeague] = useState<string | null>(null);
  const [market, setMarket] = useState<string | null>(null);
  const leagues = useResource('leagues', getLeagues);
  const explain = useExplainState();
  // Explanation mode reloads the board with `provenance=true` (a new key), so the numbers on screen are the ones
  // explained (F07).
  const mode = explain.explaining ? `:explain:${explain.revision}` : '';
  const board = useResource(`props:${league ?? ''}${mode}`, (signal) =>
    getProps(league, signal, { provenance: explain.explaining }),
  );
  const record = (provenance: Provenance | null | undefined) =>
    explain.explaining && provenance ? ({ kind: 'record', provenance } as const) : null;

  const leagueList = leagues.data ?? [];
  const all = board.data ?? [];
  const markets = [...new Set(all.map((row) => row.market))];
  const active = market && markets.includes(market) ? market : null;
  const rows = active ? all.filter((row) => row.market === active) : all;

  const refresh = () => {
    board.reload();
    if (leagues.status === 'error') leagues.reload();
  };

  return (
    <ExplainRoot state={explain}>
    <FlatList
      style={{ backgroundColor: theme.bg }}
      contentContainerStyle={styles.content}
      contentInsetAdjustmentBehavior="automatic"
      data={rows}
      keyExtractor={(row) => `${row.player.id}-${row.market}`}
      refreshControl={<RefreshControl refreshing={board.refreshing} onRefresh={refresh} tintColor={theme.muted} />}
      ListHeaderComponent={
        <View style={styles.header}>
          <ExplainBanner asOf={earliestAsOf(all.map((row) => row.provenance?.as_of))} />
          <View style={styles.chips}>
            <FilterChips
              label="Filter by league"
              allLabel="All leagues"
              options={leagueList.map((item) => ({ value: item.key, label: item.name }))}
              value={league}
              onChange={(next) => {
                setLeague(next);
                setMarket(null);
              }}
            />
            {markets.length > 1 ? (
              <FilterChips
                label="Filter by stat"
                allLabel="All stats"
                options={markets.map((item) => ({ value: item, label: titleCase(item) }))}
                value={active}
                onChange={setMarket}
              />
            ) : null}
          </View>
          <Notice
            tone="neutral"
            text="Over rate is how often the player went over this line in recent games. It is a record of the past, not a prediction."
          />
          <DollarCaption shown={carriesDollars(board.data)} />
          {board.data && board.error !== undefined ? <Notice text="Couldn't refresh. Showing the last props loaded." /> : null}
        </View>
      }
      ListEmptyComponent={
        board.status === 'loading' ? (
          <SkeletonCards label="Loading props" />
        ) : board.status === 'error' ? (
          <ErrorState error={board.error} onRetry={refresh} />
        ) : (
          <EmptyState
            title={league ? `No props posted for ${leagueLabel(leagueList, league)}` : 'No props posted'}
            body="Props appear when sportsbooks open player markets for upcoming games. Try another league or pull down to refresh."
          />
        )
      }
      renderItem={({ item }) => (
        <View style={styles.item}>
          <ExplainScope carrier={`propboard:${item.player.id}:${item.market}`} source={record(item.provenance)}>
            <Link href={{ pathname: '/player/[id]', params: { id: item.player.id, market: item.market } }} asChild>
              <PropCard row={item} />
            </Link>
          </ExplainScope>
        </View>
      )}
    />
    </ExplainRoot>
  );
}

const styles = StyleSheet.create({
  content: { paddingHorizontal: space[4], paddingBottom: space[8] },
  header: { gap: space[2], marginBottom: space[3] },
  chips: { marginHorizontal: -space[4] },
  item: { marginBottom: space[3] },
  card: { minHeight: touchTarget, borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.panel, padding: space[4], gap: space[3] },
  top: { flexDirection: 'row', alignItems: 'flex-start', gap: space[3] },
  grow: { flex: 1, gap: 2 },
  lineBox: { alignItems: 'flex-end', gap: 2 },
  sides: { flexDirection: 'row', flexWrap: 'wrap', columnGap: space[5], rowGap: space[2] },
  best: { gap: 2 },
  inline: { flexDirection: 'row', alignItems: 'baseline', columnGap: 2 },
});
