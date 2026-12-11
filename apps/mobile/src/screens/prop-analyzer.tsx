import { Stack } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { getPlayerProps } from '@/api/client';
import { valuesAt } from '@/api/explain';
import type { PriceT, PropAnalysis, PropOffer, PropSplit, PropWindow } from '@/api/types';
import {
  ExplainBanner,
  ExplainExempt,
  ExplainRoot,
  ExplainScope,
  ExplainStat,
  Explainable,
  type FigureParts,
  useExplainOn,
  useExplainState,
} from '@/components/explain';
import { Choice } from '@/components/form';
import { Freshness } from '@/components/freshness';
import { GameLogChart, GameLogList } from '@/components/game-log-chart';
import { DollarAmounts } from '@/components/dollar-amounts';
import { Price } from '@/components/price';
import { Screen } from '@/components/screen';
import { ErrorState, Notice, Panel, PanelHeading, SkeletonCards, StatGrid } from '@/components/states';
import { Num, Txt } from '@/components/text';
import { TrendStressPanel } from '@/components/trend-stress';
import { WatchButton } from '@/components/watch-button';
import { useNow } from '@/hooks/use-now';
import { useResource } from '@/hooks/use-resource';
import { useTheme } from '@/hooks/use-theme';
import { useRememberResearch } from '@/hooks/use-today';
import { useWatchlist, watchId } from '@/hooks/use-watchlist';
import { useFlag } from '@/providers/flags';
import { useOddsFormat } from '@/providers/odds-format';
import { fontSize, radius, space } from '@/theme';
import { dollarSentence, type Dollars } from '@/utils/dollars';
import { formatDay, formatLine, formatPercent, formatPrice, titleCase } from '@/utils/format';

const WINDOWS: readonly { value: PropWindow; label: string }[] = [
  { value: '5', label: 'Last 5' },
  { value: '10', label: 'Last 10' },
  { value: '20', label: 'Last 20' },
  { value: 'season', label: 'Season' },
];
const SPLITS: readonly { value: PropSplit; label: string }[] = [
  { value: 'all', label: 'All games' },
  { value: 'home', label: 'Home' },
  { value: 'away', label: 'Away' },
  { value: 'vs_opponent', label: 'Vs opponent' },
];
const CHART_GAMES = 20;

const average = (value: number | null | undefined) => (value === null || value === undefined ? 'n/a' : value.toFixed(1));

/** "6 of 10 games", plus how many pushes the API left out of the sample. */
export function sampleText(hit: PropAnalysis['hit_rate']): string {
  const pushes = hit.pushes ? `, ${hit.pushes} push${hit.pushes > 1 ? 'es' : ''} excluded` : '';
  return `${hit.over_count} of ${hit.sample_size} games${pushes}`;
}

/** `sampleText` with each count explainable (F07). */
export function sampleParts(hit: PropAnalysis['hit_rate']): FigureParts {
  const count = (name: 'over_count' | 'sample_size' | 'pushes', label: string) => ({
    path: `hit_rate.${name}`,
    shown: hit[name],
    text: String(hit[name]),
    label,
  });
  const parts: (string | ReturnType<typeof count>)[] = [count('over_count', 'Games over the line'), ' of ', count('sample_size', 'Games counted'), ' games'];
  if (hit.pushes) parts.push(', ', count('pushes', 'Pushes'), ` push${hit.pushes > 1 ? 'es' : ''} excluded`);
  return parts;
}

/** The API's 95% Wilson interval as "31% to 83%", or "n/a" when the sample is empty. */
export function rangeText(hit: PropAnalysis['hit_rate']): string {
  if (hit.ci_low === null || hit.ci_low === undefined || hit.ci_high === null || hit.ci_high === undefined) return 'n/a';
  return `${formatPercent(hit.ci_low, 0)} to ${formatPercent(hit.ci_high, 0)}`;
}

function OfferPrice({
  side,
  price,
  best,
  stale,
  path,
  book,
  dollars,
}: {
  side: 'Over' | 'Under';
  price?: PriceT | null;
  best: boolean;
  stale: boolean;
  /** The price's P0.2 path in the analysis (`offers[2].over`). */
  path: string;
  book: string;
  dollars?: Dollars | null;
}) {
  const theme = useTheme();
  const { format } = useOddsFormat();
  // With explanations on, each figure is its own button, so the cell is not read as one element.
  const grouped = !useExplainOn();
  if (!price) {
    return (
      <View style={[styles.cell, { borderLeftColor: 'transparent' }]}>
        <Txt variant="caption" tone="muted">
          {side}
        </Txt>
        <Txt variant="caption" tone="muted">
          Not offered
        </Txt>
      </View>
    );
  }
  const implied = formatPercent(price.implied_probability);
  return (
    <View
      accessible={grouped}
      accessibilityLabel={
        grouped
          ? [side, formatPrice(price, format), best ? 'best price' : null, `implied probability ${implied}`, dollarSentence(dollars)].filter(Boolean).join(', ')
          : undefined
      }
      style={[styles.cell, { borderLeftColor: best ? theme.accent : 'transparent' }, best && { backgroundColor: theme.accentSoft }]}>
      <Txt variant="caption" tone="muted">
        {side}
      </Txt>
      <Explainable path={path} shown={price} label={`${book}, ${side.toLowerCase()} price`} text={formatPrice(price, format)}>
        <Price price={price} tone={best ? 'accent' : stale ? 'muted' : 'text'} />
      </Explainable>
      {best ? (
        <Txt variant="caption" tone="accent" weight="semibold">
          Best
        </Txt>
      ) : (
        <Explainable path={path} shown={price} label={`${book}, ${side.toLowerCase()} implied probability`} text={implied} idSuffix=":note">
          <Num size={fontSize.caption} tone="muted" weight="regular">
            {implied}
          </Num>
        </Explainable>
      )}
      <DollarAmounts dollars={dollars} />
    </View>
  );
}

/** One sportsbook's line and prices for this prop. Closed markets are spelled out; stale prices are labelled. */
export function OfferRow({ offer, now, index = 0 }: { offer: PropOffer; now: Date; index?: number }) {
  const theme = useTheme();
  const open = offer.status === 'open';
  const grouped = !useExplainOn();
  const at = `offers[${index}]`;
  return (
    <View style={[styles.offer, { borderTopColor: theme.border }]}>
      <View style={styles.offerHead}>
        <View style={styles.grow}>
          <Txt variant="heading">{offer.sportsbook.name}</Txt>
          {!open ? (
            <Txt variant="caption" tone="muted" weight="medium">
              {offer.status === 'suspended' ? 'Suspended' : 'Not offered'}
            </Txt>
          ) : offer.last_updated ? (
            <ExplainExempt reason="time">
              <Freshness at={offer.last_updated} stale={offer.is_stale} now={now} />
            </ExplainExempt>
          ) : offer.is_stale ? (
            <Txt variant="caption" tone="warn">
              Stale
            </Txt>
          ) : null}
        </View>
        {open ? (
          <View
            style={styles.offerLine}
            accessible={grouped}
            accessibilityLabel={grouped ? `Line ${formatLine(offer.line) || 'not posted'}` : undefined}>
            <Txt variant="caption" tone="muted">
              Line
            </Txt>
            {offer.line === null || offer.line === undefined ? (
              <Num>n/a</Num>
            ) : (
              <Explainable path={`${at}.line`} shown={offer.line} label={`${offer.sportsbook.name} line`} text={formatLine(offer.line)}>
                <Num>{formatLine(offer.line)}</Num>
              </Explainable>
            )}
          </View>
        ) : null}
      </View>
      {open ? (
        <View style={styles.cells}>
          <OfferPrice side="Over" price={offer.over} best={offer.is_best_over} stale={offer.is_stale} path={`${at}.over`} book={offer.sportsbook.name} dollars={offer.over_dollars} />
          <OfferPrice side="Under" price={offer.under} best={offer.is_best_under} stale={offer.is_stale} path={`${at}.under`} book={offer.sportsbook.name} dollars={offer.under_dollars} />
        </View>
      ) : (
        <Txt variant="secondary" tone="muted">
          {offer.status === 'suspended' ? 'Market suspended by this book' : 'Not offered by this book'}
        </Txt>
      )}
    </View>
  );
}

/** An average to one place, or "n/a"; explainable when there is one (`averages.<name>`). */
function averageFigure(data: PropAnalysis, name: 'window' | 'season' | 'home' | 'away', label: string) {
  const value = data.averages[name];
  if (value === null || value === undefined) return 'n/a';
  return { path: `averages.${name}`, shown: value, text: average(value), label };
}

/** Everything below the selectors: the record against the line, the chart, the caveat, offers and the game log. */
export function PropAnalysisView({ data, now }: { data: PropAnalysis; now: Date }) {
  const line = data.consensus_line;
  const hit = data.hit_rate;
  const stat = titleCase(data.market);
  const log = [...data.game_log].sort((a, b) => a.date.localeCompare(b.date));
  const posted = line !== null && line !== undefined;
  const on = useExplainOn();
  // The P0.2 path of a game: its index in the answer's own `game_log`, not in the sorted copy.
  const indexOf = (game: (typeof data.game_log)[number]) => data.game_log.indexOf(game);
  const rangeOpen = hit.ci_low === null || hit.ci_low === undefined || hit.ci_high === null || hit.ci_high === undefined;
  const windowAverage = averageFigure(data, 'window', 'Average, this view');
  const seasonAverage = averageFigure(data, 'season', 'Season average');

  return (
    <>
      <Panel>
        <View style={styles.block}>
          {on && posted ? (
            <View>
              <PanelHeading title={`${stat} against the line`} />
              <View style={styles.inline}>
                <Txt variant="secondary" tone="muted">
                  Consensus line
                </Txt>
                <Explainable path="consensus_line" shown={line} label="Consensus line" text={formatLine(line)}>
                  <Txt variant="secondary" tone="muted">
                    {formatLine(line)}
                  </Txt>
                </Explainable>
              </View>
            </View>
          ) : (
            <PanelHeading
              title={`${stat} against the line`}
              description={posted ? `Consensus line ${formatLine(line)}` : 'No line is posted, so there is nothing to measure against.'}
            />
          )}
          <StatGrid>
            <ExplainStat
              label="Over rate"
              figures={hit.rate === null || hit.rate === undefined ? [] : [{ path: 'hit_rate.rate', shown: hit.rate, text: formatPercent(hit.rate, 0), label: 'Over rate' }]}
              emptyValue={formatPercent(hit.rate, 0)}
              hintParts={sampleParts(hit)}
            />
            <ExplainStat
              label="95% range"
              labelIsEcho
              figures={
                rangeOpen
                  ? []
                  : [
                      { path: 'hit_rate.ci_low', shown: hit.ci_low, text: formatPercent(hit.ci_low, 0), label: 'Range, low end' },
                      { path: 'hit_rate.ci_high', shown: hit.ci_high, text: formatPercent(hit.ci_high, 0), label: 'Range, high end' },
                    ]
              }
              emptyValue="n/a"
              separator=" to "
              hint={{ words: 'Wilson interval. Wider means less evidence.' }}
            />
            <ExplainStat
              label="Average, this view"
              figures={typeof windowAverage === 'string' ? [] : [windowAverage]}
              emptyValue="n/a"
            />
            <ExplainStat
              label="Season average"
              figures={typeof seasonAverage === 'string' ? [] : [seasonAverage]}
              emptyValue="n/a"
              hintParts={['Home ', averageFigure(data, 'home', 'Home average'), ', away ', averageFigure(data, 'away', 'Away average')]}
            />
          </StatGrid>
          {!posted ? (
            <Txt variant="secondary" tone="muted" style={styles.center}>
              The game log will chart here once a line is posted.
            </Txt>
          ) : log.length === 0 ? (
            <Txt variant="secondary" tone="muted" style={styles.center}>
              No games in this view. Try a wider window or another split.
            </Txt>
          ) : (
            <>
              <GameLogChart
                line={line}
                games={log.slice(-CHART_GAMES)}
                summary={`${data.player.name} ${stat}: over ${formatLine(line)} in ${hit.over_count} of ${hit.sample_size} games shown`}
                indexOf={indexOf}
              />
              {/* One plotted series: every bar's value, sent as the API wrote it (P0.2's `game_log[*].value`). */}
              {on ? (
                <Explainable
                  path="game_log[*].value"
                  shown={valuesAt(data, 'game_log[*].value')}
                  label={`${data.player.name} game log`}
                  text="Explain these bars">
                  <Txt variant="caption" tone="muted">
                    Explain these bars
                  </Txt>
                </Explainable>
              ) : null}
            </>
          )}
          <ExplainExempt reason="echo">
            <Notice tone="neutral" title="A record, not a forecast" text={data.caveat} />
          </ExplainExempt>
          <TrendStressPanel stress={data.trend_stress} />
        </View>
      </Panel>

      <Panel>
        <View style={styles.block}>
          <PanelHeading
            title="Lines and prices by book"
            description="Books can post different lines. Best is marked among books at the consensus line."
          />
          {data.offers.length === 0 ? (
            <Txt variant="secondary" tone="muted">
              No sportsbook is offering this prop right now.
            </Txt>
          ) : (
            <View>
              {data.offers.map((offer, index) => (
                <OfferRow key={offer.sportsbook.key} offer={offer} now={now} index={index} />
              ))}
            </View>
          )}
        </View>
      </Panel>

      <Panel>
        <View style={styles.block}>
          <ExplainExempt reason="count">
            <PanelHeading title="Game log" description={`${log.length} ${log.length === 1 ? 'game' : 'games'} in this view, most recent first`} />
          </ExplainExempt>
          <GameLogList games={[...log].reverse()} indexOf={indexOf} />
        </View>
      </Panel>
    </>
  );
}

export function PropAnalyzerScreen({ playerId, initialMarket }: { playerId: string; initialMarket?: string }) {
  const now = useNow();
  const watchlist = useWatchlist();
  const [market, setMarket] = useState<string | undefined>(initialMarket);
  const [window, setWindow] = useState<PropWindow>('10');
  const [split, setSplit] = useState<PropSplit>('all');
  const explain = useExplainState();
  // Explanation mode reloads the analysis with `provenance=true` (a new key), so the numbers on screen are the ones
  // explained (F07).
  const mode = explain.explaining ? `:explain:${explain.revision}` : '';
  // The trend stress test (F10) is asked for only while its flag is on; off, the request is the one sent before.
  const trendStress = useFlag('trend_stress');
  const analysis = useResource(
    `player-props:${playerId}:${market ?? ''}:${window}:${split}${trendStress ? ':trend' : ''}${mode}`,
    (signal) =>
      getPlayerProps(
        playerId,
        trendStress ? { market, window, split, trendStress } : { market, window, split },
        signal,
        { provenance: explain.explaining },
      ),
  );
  // Selectors stay on screen while a new view loads, so they are drawn from the last answer for this player.
  const [shown, setShown] = useState<PropAnalysis | undefined>(undefined);
  if (analysis.data && analysis.data !== shown) setShown(analysis.data);
  const frame = analysis.data ?? (shown?.player.id === playerId ? shown : undefined);
  // Today (F04): remembered on this device for its "Pick up where you left off" card, only while its flag is on.
  useRememberResearch(analysis.data ? `player:${playerId}` : null);
  const player = frame?.player;

  return (
    <Screen refreshing={analysis.refreshing} onRefresh={analysis.reload}>
      <Stack.Screen options={{ title: player?.name ?? 'Player props' }} />
      <ExplainRoot state={explain}>
      <ExplainBanner asOf={analysis.data?.provenance?.as_of} />

      {player && frame ? (
        <>
          <View style={styles.block}>
            <Txt variant="title" accessibilityRole="header">
              {player.name}
            </Txt>
            <ExplainExempt reason="time">
            <Txt variant="secondary" tone="muted">
              {player.team.name}
              {player.position ? `, ${player.position}` : ''}
              {frame.opponent ? `. Next: ${frame.opponent.name}` : ''}
              {frame.next_event ? `, ${formatDay(frame.next_event.start_time)}` : ''}
            </Txt>
            </ExplainExempt>
            <WatchButton kind="player" refId={player.id} name={player.name} itemId={watchId(watchlist.data, 'player', player.id)} />
          </View>
          <ExplainExempt reason="input">
          <Panel>
            <View style={styles.block}>
              <Choice
                label="Stat"
                options={frame.available_markets.map((item) => ({ value: item, label: titleCase(item) }))}
                value={frame.market}
                onChange={setMarket}
              />
              <Choice label="Games" options={WINDOWS} value={window} onChange={setWindow} />
              <Choice label="Split" options={SPLITS} value={split} onChange={setSplit} />
            </View>
          </Panel>
          </ExplainExempt>
        </>
      ) : null}

      {analysis.status === 'loading' ? (
        <SkeletonCards label="Loading the prop analysis" />
      ) : analysis.status === 'error' ? (
        <ErrorState error={analysis.error} onRetry={analysis.reload} />
      ) : analysis.data ? (
        <>
          {analysis.error !== undefined ? <Notice text="Couldn't refresh. Showing the last analysis loaded." /> : null}
          <ExplainScope
            carrier={`playerprops:${analysis.data.player.id}:${analysis.data.market}`}
            source={explain.explaining && analysis.data.provenance ? { kind: 'record', provenance: analysis.data.provenance } : null}>
            <PropAnalysisView data={analysis.data} now={now} />
          </ExplainScope>
        </>
      ) : null}
      </ExplainRoot>
    </Screen>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  center: { textAlign: 'center', paddingVertical: space[4] },
  grow: { flex: 1, gap: 2 },
  offer: { gap: space[2], paddingVertical: space[3], borderTopWidth: StyleSheet.hairlineWidth },
  offerHead: { flexDirection: 'row', alignItems: 'flex-start', gap: space[3] },
  offerLine: { alignItems: 'flex-end', gap: 2 },
  cells: { flexDirection: 'row', gap: space[2] },
  inline: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', columnGap: space[1] },
  cell: { flex: 1, gap: 2, paddingVertical: space[2], paddingHorizontal: space[2], borderLeftWidth: 3, borderRadius: radius.cell },
});
