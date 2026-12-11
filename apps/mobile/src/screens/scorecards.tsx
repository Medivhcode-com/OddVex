import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { getScorecardRecords, getScorecards, getScorecardSeries, isFeatureDisabled, isPlanRequired } from '@/api/client';
import type { ScorecardFigure, ScorecardRecord, ScorecardSeries, ScorecardSeriesBrief, ScorecardSummary } from '@/api/types';
import { Screen } from '@/components/screen';
import { Button, EmptyState, ErrorState, Notice, Panel, PanelHeading, SkeletonCards } from '@/components/states';
import { Num, Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useOddsFormat } from '@/providers/odds-format';
import { fontSize, space } from '@/theme';
import { formatDateTime, formatLine, formatPercent, formatPrice, formatSignedPercent } from '@/utils/format';

/**
 * Open scorecards (F12): the value flag scorecard's current series. Every number is the API's (the
 * `scorecard.series_summary` figures and the stored `scorecard.value_flag` records); this screen only formats them.
 */

const SIGNAL = 'value_flags';
export const NOT_AVAILABLE = 'Open scorecards are not available right now.';
export const PLAN_REQUIRED = 'Open scorecards are not included in your plan.';
export const QUIET = 'Quiet Mode is on, so scorecard figures and records are not shown. The method and its limits are below.';
export const EDGE_NOTE =
  "This is the method's own estimate when it flagged the price. Flags are chosen because it is above zero, so it is not a measured return.";

type Kind = 'signed' | 'rate';

function percent(value: number, kind: Kind, digits: number): string {
  return kind === 'signed' ? formatSignedPercent(value, digits) : formatPercent(value, digits);
}

/** "n = 33 in 30 games". */
export function sampleText(sampleSize: number, games: number): string {
  return `n = ${sampleSize} in ${games} ${games === 1 ? 'game' : 'games'}`;
}

/** The figure's value, or "Not enough data" when the API withheld it. */
export function figureValue(figure: ScorecardFigure, kind: Kind, digits = 2): string {
  return figure.value === null || figure.value === undefined ? 'Not enough data' : percent(figure.value, kind, digits);
}

/** "n = 33 in 30 games; 95% interval −0.30% to +1.14%", or what a withheld figure needs. */
export function figureDetail(figure: ScorecardFigure, kind: Kind, summary: Pick<ScorecardSummary, 'min_sample' | 'min_games' | 'confidence_level'>, digits = 2): string {
  const sample = sampleText(figure.sample_size, figure.games);
  if (figure.value === null || figure.value === undefined || figure.ci_low === null || figure.ci_low === undefined || figure.ci_high === null || figure.ci_high === undefined) {
    return `${sample}; ${summary.min_sample} records in ${summary.min_games} games needed`;
  }
  return `${sample}; ${Math.round(summary.confidence_level * 100)}% interval ${percent(figure.ci_low, kind, digits)} to ${percent(figure.ci_high, kind, digits)}`;
}

export function beatCloseText(beat: boolean | null | undefined): string {
  if (beat === true) return 'Yes';
  if (beat === false) return 'No';
  return 'Not compared';
}

export function resultText(result: string | null | undefined): string {
  if (result === 'won') return 'Won';
  if (result === 'lost') return 'Lost';
  if (result === 'push') return 'Push';
  return 'No result';
}

const REASONS: Record<string, string> = {
  no_closing_capture: 'No capture close enough to the start',
  line_not_quoted_at_close: 'The line was not quoted at the close',
  too_few_books_at_close: 'Fewer than 2 books quoted it at the close',
};

export function closingReasonText(reason: string | null | undefined): string {
  if (!reason) return '';
  return REASONS[reason] ?? 'No closing line';
}

type Abstentions = ScorecardSeries['abstentions'];

/**
 * Every coverage count the API sends, labelled as on the web page and in its order. Typed over every key of the
 * answer, so a count the API adds fails the typecheck until it has a label here.
 */
export const ABSTENTION_LABELS: Record<keyof Abstentions, string> = {
  games_scored: 'Games scored',
  games_no_live_capture: 'Games never seen in progress',
  games_listed_upcoming: 'Games still listed as upcoming after 72 hours',
  games_archive_pruned: 'Games whose snapshots were pruned first',
  games_error: 'Games whose snapshots could not be read',
  games_without_closing: 'Scored games without a closing capture',
  games_without_final: 'Scored games without a final score',
  games_with_capture_gaps: 'Scored games with a gap between captures',
  captures_read: 'Pregame captures read',
  captures_skipped: 'Older pregame captures not read',
  outcome_checks: 'Outcome comparisons',
  outcome_abstentions: 'Comparisons skipped: fewer than 2 other books',
  flags_over_cap: 'Flags beyond 24 a game',
  flag_errors: 'Flags whose calculation refused',
};

/** "Series 3 (current), recorded under … Started …; figures as of the game scored …." The as-of time of every figure (hard rule 2). */
export function seriesText(series: ScorecardSeriesBrief, asOf: string | null | undefined): string {
  const versions = `${series.signal_method} version ${series.signal_version}, ${series.scoring_method} version ${series.scoring_version}, builder rules version ${series.rules_version}`;
  const figures = asOf ? `; figures as of the game scored ${formatDateTime(asOf)}` : '';
  return `Series ${series.id} (${series.current ? 'current' : 'closed'}), recorded under ${versions}. Started ${formatDateTime(series.started_at)}${figures}.`;
}

function currentSeries(series: readonly ScorecardSeriesBrief[]): ScorecardSeriesBrief | undefined {
  return series.find((s) => s.current) ?? series[series.length - 1];
}

function FigureBlock({ label, figure, kind, summary, digits = 2, note }: { label: string; figure: ScorecardFigure; kind: Kind; summary: ScorecardSummary; digits?: number; note?: string }) {
  const value = figureValue(figure, kind, digits);
  const detail = figureDetail(figure, kind, summary, digits);
  return (
    <View style={styles.figure} accessible accessibilityLabel={`${label}: ${value}. ${detail}.${note ? ` ${note}` : ''}`}>
      <Txt variant="secondary" tone="muted">
        {label}
      </Txt>
      <Num size={fontSize.score} weight="semibold">
        {value}
      </Num>
      <Txt variant="caption" tone="muted">
        {detail}
      </Txt>
      {note ? (
        <Txt variant="caption" tone="muted">
          {note}
        </Txt>
      ) : null}
    </View>
  );
}

function RecordRow({ record }: { record: ScorecardRecord }) {
  const { format } = useOddsFormat();
  const when = `Flagged ${formatDateTime(record.flagged_at)}. Scored ${formatDateTime(record.scored_at)}.`;
  const game = `${record.event.away_team.name} at ${record.event.home_team.name}`;
  const line = record.line === null || record.line === undefined ? '' : ` ${formatLine(record.line, { signed: record.market === 'spread' })}`;
  const outcome = `${record.outcome_name}${line}`;
  const price = `${formatPrice(record.price, format)} at ${record.sportsbook.name}`;
  const consensus = `Consensus ${formatPercent(record.consensus_probability)} of ${record.books_in_consensus} books`;
  const edge = `Edge at the flag ${formatSignedPercent(record.edge, 2)}`;
  const closing = record.closing_probability === null || record.closing_probability === undefined ? 'Closing probability: none' : `Closing probability ${formatPercent(record.closing_probability)}`;
  const clv = record.clv === null || record.clv === undefined ? `No closing line: ${closingReasonText(record.closing_reason)}` : `CLV ${formatSignedPercent(record.clv, 2)}`;
  const beat = `Beat the close: ${beatCloseText(record.beat_close)}`;
  const result = `Result: ${resultText(record.result)}`;
  return (
    <View style={styles.record} accessible accessibilityLabel={`${when} ${game}. ${outcome}, ${record.market}. ${price}. ${consensus}. ${edge}. ${closing}. ${clv}. ${beat}. ${result}.`}>
      <Txt variant="caption" tone="muted">
        {when}
      </Txt>
      <Txt weight="medium">{game}</Txt>
      <Txt variant="secondary">
        {outcome} ({record.market}), {price}
      </Txt>
      <Txt variant="caption" tone="muted">
        {consensus}. {edge}.
      </Txt>
      <Txt variant="caption" tone="muted">
        {closing}. {clv}. {beat}. {result}.
      </Txt>
    </View>
  );
}

type OlderRecords = { revision: number; pages: number[]; records: ScorecardRecord[]; next: number | null; error: boolean; loading: boolean };

/**
 * The series' records, newest first, with older pages on request. `revision` goes up on each pull-to-refresh: the first page
 * reloads, and older pages loaded before it are dropped, so no page from before the refresh stays under the newer figures. The
 * caller keys this component by series id, so a new series starts with no older pages.
 */
function Records({ seriesId, revision }: { seriesId: number; revision: number }) {
  const first = useResource(`scorecard-records:${seriesId}`, (signal) => getScorecardRecords(SIGNAL, seriesId, null, signal), revision);
  const [olderState, setOlder] = useState<OlderRecords>({ revision, pages: [], records: [], next: null, error: false, loading: false });
  const older = olderState.revision === revision ? olderState : { revision, pages: [], records: [], next: null, error: false, loading: false };
  if (first.status === 'loading') return <SkeletonCards label="Loading records" count={1} />;
  if (first.status === 'error' || !first.data) return <ErrorState error={first.error} onRetry={first.reload} />;
  const records = [...first.data.records, ...older.records];
  const next = older.pages.length === 0 ? (first.data.next_before ?? null) : older.next;
  const loadOlder = async () => {
    if (next === null) return;
    setOlder({ ...older, loading: true, error: false });
    try {
      const page = await getScorecardRecords(SIGNAL, seriesId, next);
      setOlder((current) =>
        current.revision === revision
          ? { revision, pages: [...current.pages, next], records: [...current.records, ...page.records], next: page.next_before ?? null, error: false, loading: false }
          : current,
      );
    } catch {
      setOlder((current) => (current.revision === revision ? { ...current, error: true, loading: false } : current));
    }
  };
  if (records.length === 0) return <EmptyState title="No records yet" body="This series has no records yet." />;
  return (
    <Panel>
      <View style={styles.block}>
        <PanelHeading title="Records" description="Newest first. Written once, after the game, and never changed." />
        {records.map((record) => (
          <RecordRow key={record.id} record={record} />
        ))}
        {older.error ? <Notice text="Couldn't load older records. Try again." /> : null}
        {next !== null ? <Button label={older.loading ? 'Loading older records' : 'Load older records'} variant="secondary" onPress={loadOlder} /> : null}
      </View>
    </Panel>
  );
}

function Detail({ detail, revision }: { detail: ScorecardSeries; revision: number }) {
  const summary = detail.summary;
  const counts = (Object.keys(ABSTENTION_LABELS) as (keyof Abstentions)[]).map((key) => [ABSTENTION_LABELS[key], detail.abstentions[key]] as const);
  return (
    <>
      {summary ? (
        <>
          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Compared with the closing line" description={`${summary.records} records in ${summary.games} games`} />
              <FigureBlock label="Mean closing line value" figure={summary.mean_clv} kind="signed" summary={summary} />
              <FigureBlock label="Share that beat the closing line" figure={summary.beat_close_rate} kind="rate" summary={summary} digits={1} />
              <Txt variant="caption" tone="muted">
                {`Results: ${summary.results.won} won, ${summary.results.lost} lost, ${summary.results.push} push, ${summary.results.no_result} without a result. Without a closing line: ${summary.records_without_close.no_closing_capture} with no capture close enough to the start, ${summary.records_without_close.line_not_quoted_at_close} whose line was not quoted at the close, ${summary.records_without_close.too_few_books_at_close} quoted by fewer than 2 books at the close.`}
              </Txt>
            </View>
          </Panel>
          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Calibration" description="How often the flagged outcome won, by the consensus probability at the flag." />
              {summary.calibration.map((bin) => {
                const figure = { sample_size: bin.sample_size, games: bin.games, value: bin.observed_rate ?? null, ci_low: bin.ci_low ?? null, ci_high: bin.ci_high ?? null };
                return (
                  <FigureBlock
                    key={bin.low}
                    label={`Consensus ${formatPercent(bin.low, 0)} to ${formatPercent(bin.high, 0)}`}
                    figure={figure}
                    kind="rate"
                    summary={summary}
                    digits={1}
                    note={bin.mean_predicted === null || bin.mean_predicted === undefined ? 'Mean consensus: none' : `Mean consensus ${formatPercent(bin.mean_predicted)}`}
                  />
                );
              })}
            </View>
          </Panel>
          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Edge as estimated at the flag" />
              <FigureBlock label="Mean edge at the flag" figure={summary.mean_edge_at_flag} kind="signed" summary={summary} note={EDGE_NOTE} />
            </View>
          </Panel>
        </>
      ) : (
        <Notice tone="neutral" title="Quiet Mode" text={QUIET} />
      )}
      <Panel>
        <View style={styles.block}>
          <PanelHeading title="What was considered but not scored" />
          {counts.map(([label, count]) => (
            <View key={label} style={styles.count} accessible accessibilityLabel={`${label}: ${count}`}>
              <Txt variant="secondary" style={styles.countLabel}>
                {label}
              </Txt>
              <Num>{count}</Num>
            </View>
          ))}
        </View>
      </Panel>
      <Panel>
        <View style={styles.block}>
          <PanelHeading title="Method and limits" />
          <Txt variant="secondary">{detail.method}</Txt>
          <Txt variant="secondary">{detail.scoring}</Txt>
          {detail.limits.map((limit) => (
            <Txt key={limit} variant="caption" tone="muted">
              {`• ${limit}`}
            </Txt>
          ))}
        </View>
      </Panel>
      {summary ? <Records key={detail.series.id} seriesId={detail.series.id} revision={revision} /> : null}
    </>
  );
}

export function ScorecardsScreen() {
  const index = useResource('scorecards', getScorecards);
  const series = index.data ? currentSeries(index.data.signals.find((s) => s.key === SIGNAL)?.series ?? []) : undefined;
  const detail = useResource(`scorecard:${series?.id ?? 'none'}`, (signal) =>
    series ? getScorecardSeries(SIGNAL, series.id, signal) : Promise.resolve(null),
  );
  const [revision, setRevision] = useState(0);
  const refresh = () => {
    index.reload();
    detail.reload();
    setRevision((n) => n + 1);
  };
  const failed = index.error ?? detail.error;

  return (
    <Screen refreshing={index.refreshing || detail.refreshing} onRefresh={refresh}>
      <Txt variant="secondary" tone="muted">
        A public record of every value flag from the snapshot archive, and how each flagged price compared with the closing line. A description of the past, not a
        prediction.
      </Txt>
      {isFeatureDisabled(failed) ? (
        <Notice tone="neutral" text={NOT_AVAILABLE} />
      ) : isPlanRequired(failed) ? (
        <Notice tone="neutral" title="Not in your plan" text={PLAN_REQUIRED} />
      ) : index.status === 'loading' || (series && detail.status === 'loading') ? (
        <SkeletonCards label="Loading the scorecard" count={2} />
      ) : index.status === 'error' || !index.data ? (
        <ErrorState error={index.error} onRetry={refresh} />
      ) : !series ? (
        <EmptyState title="No records yet" body="Records appear about two days after scoring starts: a game is scored once its final score is in." />
      ) : detail.status === 'error' || !detail.data ? (
        <ErrorState error={detail.error} onRetry={refresh} />
      ) : (
        <>
          <Txt variant="caption" tone="muted">
            {seriesText(series, detail.data.as_of)}
          </Txt>
          <Notice
            tone="warn"
            title="Preview data"
            text={
              detail.data.data_mode === 'synthetic'
                ? 'This preview runs on synthetic data: every book is the same model plus a margin and noise, so no record here reflects a real price.'
                : 'This preview replays past games with simulated books, so no record here reflects a real price.'
            }
          />
          <Detail detail={detail.data} revision={revision} />
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  figure: { gap: 2 },
  record: { gap: 2, paddingVertical: space[2] },
  count: { flexDirection: 'row', justifyContent: 'space-between', gap: space[3] },
  countLabel: { flex: 1 },
});
