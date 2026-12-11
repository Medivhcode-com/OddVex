import { StyleSheet, View } from 'react-native';

import type { BookRow, ConsensusOutcome, Outcome } from '@/api/types';
import { Mark } from '@/components/badge';
import { DollarAmounts } from '@/components/dollar-amounts';
import { Explainable, useExplainOn } from '@/components/explain';
import { Freshness } from '@/components/freshness';
import { Price } from '@/components/price';
import { Num, Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { useOddsFormat } from '@/providers/odds-format';
import { useClearMode } from '@/providers/profile';
import { fontSize, radius, space } from '@/theme';
import { dollarLines, dollarSentence } from '@/utils/dollars';
import { formatLine, formatPercent, formatPrice } from '@/utils/format';

export type OddsColumn = { key: string; name: string };

/** "+3.5" for a spread, "O 44.5" / "U 44.5" for a total, nothing for a moneyline. */
export function lineText(market: string, outcome: Pick<Outcome, 'key' | 'line'>): string | null {
  if (outcome.line === null || outcome.line === undefined) return null;
  if (market === 'spread') return formatLine(outcome.line, { signed: true });
  const side = outcome.key.startsWith('over') ? 'O' : outcome.key.startsWith('under') ? 'U' : '';
  return `${side} ${formatLine(outcome.line)}`.trim();
}

const closedCopy = {
  suspended: { status: 'Suspended', detail: 'Market suspended by this book' },
  unavailable: { status: 'Not offered', detail: 'Not offered by this book' },
} as const;

function PriceCell({
  market,
  column,
  outcome,
  stale,
  at,
  book,
}: {
  market: string;
  column: OddsColumn;
  outcome?: Outcome;
  stale: boolean;
  /** The outcome's P0.2 path in its carrier (`books[0].outcomes[1]`). */
  at: string;
  book: string;
}) {
  const theme = useTheme();
  const { format } = useOddsFormat();
  // With explanations on, each figure is its own button, so the cell is not read as one element.
  const grouped = !useExplainOn();
  const clear = useClearMode();

  if (!outcome) {
    return (
      <View style={[styles.cell, { borderLeftColor: 'transparent' }]}>
        <Txt variant="caption" tone="muted" numberOfLines={1}>
          {column.name}
        </Txt>
        <Txt variant="caption" tone="muted">
          Not offered
        </Txt>
      </View>
    );
  }

  const line = lineText(market, outcome);
  const best = outcome.is_best;
  const tone = best ? 'accent' : stale ? 'muted' : 'text';
  const implied = formatPercent(outcome.price.implied_probability);
  // With Implied % chosen the price is the implied probability: it is said and shown once, not again underneath.
  const priceIsImplied = format === 'implied_probability';
  const label = [
    line ? `${outcome.name} ${line}` : outcome.name,
    priceIsImplied ? `implied probability ${implied}` : formatPrice(outcome.price, format),
    best ? 'best price' : null,
    priceIsImplied ? null : `implied probability ${implied}`,
    dollarSentence(outcome.dollars, { basis: false }),
  ]
    .filter(Boolean)
    .join(', ');

  return (
    <View
      accessible={grouped}
      accessibilityLabel={grouped ? label : undefined}
      style={[
        styles.cell,
        { borderLeftColor: best ? theme.accent : 'transparent' },
        best && { backgroundColor: theme.accentSoft },
      ]}>
      <Txt variant="caption" tone="muted" numberOfLines={1}>
        {outcome.name}
      </Txt>
      <View style={styles.priceLine}>
        {line ? (
          <Explainable path={`${at}.line`} shown={outcome.line} label={`${book}, ${outcome.name} line`} text={line}>
            <Num size={fontSize.caption} tone={best ? 'accent' : 'muted'} weight="regular">
              {line}
            </Num>
          </Explainable>
        ) : null}
        <Explainable path={`${at}.price`} shown={outcome.price} label={`${book}, ${outcome.name} price`} text={formatPrice(outcome.price, format)}>
          <Price price={outcome.price} tone={tone} />
        </Explainable>
      </View>
      {best && clear ? (
        // F08 Clear Mode: the best price spelled out, with a check mark, in the text colour.
        <View style={styles.bestLine}>
          <Mark shape="check" color={theme.text} />
          <Txt variant="caption" weight="semibold">
            Best price
          </Txt>
        </View>
      ) : best ? (
        <Txt variant="caption" tone="accent" weight="semibold">
          Best
        </Txt>
      ) : priceIsImplied ? null : (
        <Explainable path={`${at}.price`} shown={outcome.price} label={`${book}, ${outcome.name} implied probability`} text={implied} idSuffix=":note">
          <Num size={fontSize.caption} tone="muted" weight="regular">
            {implied}
          </Num>
        </Explainable>
      )}
      <DollarAmounts dollars={outcome.dollars} showBasis={false} />
    </View>
  );
}

/**
 * One sportsbook: name, freshness, hold, and a price cell per outcome.
 * The best price gets the accent bar, the tint and the word "Best". Closed markets are spelled out.
 */
export function OddsRow({
  book,
  market,
  columns,
  hold,
  now,
  bookIndex = 0,
  holdIndex = 0,
}: {
  book: BookRow;
  market: string;
  columns: readonly OddsColumn[];
  hold?: number;
  now: Date;
  /** The book's index in the odds answer's `books`, for the explanation paths. */
  bookIndex?: number;
  /** The index of this book's hold in the answer's `holds`. */
  holdIndex?: number;
}) {
  const theme = useTheme();
  const grouped = !useExplainOn();
  const open = book.status === 'open';
  // Anything that is not open and not explicitly suspended is treated as not offered.
  const closed = book.status === 'suspended' ? closedCopy.suspended : closedCopy.unavailable;
  return (
    <View style={[styles.row, { borderTopColor: theme.border }]}>
      <View style={styles.head}>
        <View style={styles.book}>
          <Txt variant="heading" numberOfLines={2}>
            {book.sportsbook.name}
          </Txt>
          {!open ? (
            <Txt variant="caption" tone="muted" weight="medium">
              {closed.status}
            </Txt>
          ) : book.last_updated ? (
            <Freshness at={book.last_updated} stale={book.is_stale} now={now} />
          ) : book.is_stale ? (
            // Stale with no update time (the API marks a quote without a timestamp stale): the word and the
            // diamond, without an age.
            <View style={styles.stale}>
              <Mark shape="diamond" color={theme.warn} />
              <Txt variant="caption" tone="warn">
                Stale
              </Txt>
            </View>
          ) : null}
        </View>
        {open && hold !== undefined ? (
          <View style={styles.hold} accessible={grouped} accessibilityLabel={grouped ? `Hold ${formatPercent(hold)}` : undefined}>
            <Txt variant="caption" tone="muted">
              Hold
            </Txt>
            <Explainable path={`holds[${holdIndex}].hold`} shown={hold} label={`${book.sportsbook.name} hold`} text={formatPercent(hold)}>
              <Num size={fontSize.secondary} tone="muted">
                {formatPercent(hold)}
              </Num>
            </Explainable>
          </View>
        ) : null}
      </View>
      {open ? (
        <View style={styles.cells}>
          {columns.map((column) => {
            const outcomeIndex = book.outcomes.findIndex((outcome) => outcome.key === column.key);
            return (
              <PriceCell
                key={column.key}
                market={market}
                column={column}
                outcome={outcomeIndex < 0 ? undefined : book.outcomes[outcomeIndex]}
                stale={book.is_stale}
                at={`books[${bookIndex}].outcomes[${outcomeIndex}]`}
                book={book.sportsbook.name}
              />
            );
          })}
        </View>
      ) : (
        <Txt variant="secondary" tone="muted">
          {closed.detail}
        </Txt>
      )}
    </View>
  );
}

/** The API's no-vig consensus probability per outcome, and how many books went into it. */
export function ConsensusRow({ outcomes, booksUsed }: { outcomes: readonly ConsensusOutcome[]; booksUsed: number }) {
  const theme = useTheme();
  // Dollar View (F06): what the fair price is, said once for the row.
  const first = outcomes[0]?.fair_dollars;
  const basis = first ? dollarLines(first).basis : null;
  const grouped = !useExplainOn();
  return (
    <View style={[styles.row, { borderTopColor: theme.borderStrong }]}>
      <View style={styles.book}>
        <Txt variant="heading">No-vig consensus</Txt>
        {grouped ? (
          <Txt variant="caption" tone="muted">
            {booksUsed} {booksUsed === 1 ? 'book' : 'books'}
          </Txt>
        ) : (
          <View style={styles.booksUsed}>
            <Explainable path="consensus.books_used" shown={booksUsed} label="Books in the consensus" text={String(booksUsed)}>
              <Txt variant="caption" tone="muted">
                {booksUsed}
              </Txt>
            </Explainable>
            <Txt variant="caption" tone="muted">
              {booksUsed === 1 ? 'book' : 'books'}
            </Txt>
          </View>
        )}
        {basis ? (
          <Txt variant="caption" tone="muted">
            {basis}
          </Txt>
        ) : null}
      </View>
      <View style={styles.cells}>
        {outcomes.map((outcome, index) => (
          <View
            key={outcome.key}
            accessible={grouped}
            accessibilityLabel={
              grouped
                ? [`${outcome.name}, no-vig probability ${formatPercent(outcome.no_vig_probability)}`, dollarSentence(outcome.fair_dollars, { fairPrice: true, basis: false })]
                    .filter(Boolean)
                    .join('. ')
                : undefined
            }
            style={[styles.cell, { borderLeftColor: 'transparent' }]}>
            <Txt variant="caption" tone="muted" numberOfLines={1}>
              {outcome.name}
            </Txt>
            <Explainable
              path={`consensus.outcomes[${index}].no_vig_probability`}
              shown={outcome.no_vig_probability}
              label={`No-vig consensus probability, ${outcome.name}`}
              text={formatPercent(outcome.no_vig_probability)}>
              <Num>{formatPercent(outcome.no_vig_probability)}</Num>
            </Explainable>
            <DollarAmounts dollars={outcome.fair_dollars} fairPrice showBasis={false} />
          </View>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { borderTopWidth: StyleSheet.hairlineWidth, paddingVertical: space[3], gap: space[2] },
  head: { flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: space[3] },
  book: { flex: 1, gap: 2 },
  hold: { alignItems: 'flex-end', gap: 2 },
  stale: { flexDirection: 'row', alignItems: 'center', gap: space[1] + 2 },
  cells: { flexDirection: 'row', gap: space[2] },
  cell: {
    flex: 1,
    minHeight: 64,
    justifyContent: 'center',
    gap: 2,
    paddingVertical: space[2],
    paddingHorizontal: space[2],
    borderRadius: radius.cell,
    borderLeftWidth: 3,
  },
  booksUsed: { flexDirection: 'row', gap: space[1] },
  bestLine: { flexDirection: 'row', alignItems: 'center', gap: space[1] },
  priceLine: { flexDirection: 'row', alignItems: 'baseline', flexWrap: 'wrap', columnGap: space[1] + 2 },
});
