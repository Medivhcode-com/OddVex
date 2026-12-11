import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { ValueRow } from '@/api/types';
import { Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { radius, space, touchTarget } from '@/theme';
import { formatAge, formatPercent, formatSignedPercent } from '@/utils/format';

type Stress = NonNullable<ValueRow['stress']>;

export const NO_COMPARISON = 'No comparison left';
export const ERASES_NOTE = 'Best price no longer beats the consensus';

/**
 * The verdict of a row's stress test (F09), in words. It follows only the API's booleans, `coverage_min_books`,
 * `books_in_consensus` and the number of books: no threshold is held here. `null` when the row has none.
 */
export function stressSummary(row: Pick<ValueRow, 'books_in_consensus' | 'stress'>): string | null {
  const stress = row.stress;
  if (!stress) return null;
  if (stress.thin_coverage && stress.one_book_erases) {
    return 'Fragile: few books, and without one book the best price no longer beats the consensus';
  }
  if (stress.one_book_erases) return 'Fragile: without one book, the best price no longer beats the consensus';
  if (stress.thin_coverage) {
    return `Fragile: ${row.books_in_consensus} books in the consensus, fewer than ${stress.coverage_min_books}`;
  }
  if (stress.fragile) return 'Fragile';
  return `The best price still beats the consensus with any one of these ${stress.books.length} books removed`;
}

/** One book's lines, as the API gives them: no arithmetic, only formatting. */
export function stressBookLines(stress: Stress): { key: string; title: string; age: string; noVig: string; without: string; note: string | null }[] {
  const names = new Map(stress.books.map((book) => [book.sportsbook.key, book.sportsbook.name]));
  return stress.books.map((book) => {
    const best = book.best_book_without_key === null ? null : (names.get(book.best_book_without_key) ?? book.best_book_without_key);
    const without =
      best === null || book.consensus_without === null || book.edge_without === null
        ? `Without it: ${NO_COMPARISON}`
        : `Without it: best price at ${best}, consensus ${formatPercent(book.consensus_without)}, edge ${formatSignedPercent(book.edge_without, 2)}`;
    return {
      key: book.sportsbook.key,
      title: `${book.sportsbook.name}, ${book.role === 'best' ? 'best price' : 'consensus'}`,
      age: `Quote age ${book.age_seconds} s`,
      noVig: `No-vig probability ${formatPercent(book.no_vig_probability)}`,
      without,
      note: book.erases ? ERASES_NOTE : null,
    };
  });
}

export function stressFooter(stress: Stress, now: Date): string {
  return (
    `Ages measured ${formatAge(stress.as_of, now)}. Each line recomputes the comparison without one book and checks it ` +
    'against an edge of 0, not against your minimum-edge filter. This shows how much the comparison leans on single ' +
    'books. It is not a prediction.'
  );
}

/**
 * The consensus stress test of one value row: which books fed the comparison, how old each quote was, and the
 * comparison without each book. Collapsed until pressed. Renders nothing when the API sent no `stress`.
 */
export function ConsensusStress({ row, now }: { row: ValueRow; now: Date }) {
  const theme = useTheme();
  const [expanded, setExpanded] = useState(false);
  const summary = stressSummary(row);
  const stress = row.stress;
  if (!stress || summary === null) return null;
  return (
    <View style={[styles.panel, { backgroundColor: theme.surface, borderColor: theme.border }]}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded }}
        accessibilityLabel={`Stress test: ${summary}`}
        accessibilityHint={expanded ? 'Hides the books behind this comparison' : 'Shows the books behind this comparison'}
        onPress={() => setExpanded((open) => !open)}
        style={styles.toggle}>
        <Txt variant="secondary" weight="medium">
          Stress test: {summary}
        </Txt>
      </Pressable>
      {expanded ? (
        <View style={styles.body}>
          {stressBookLines(stress).map((line) => (
            <View key={line.key} style={[styles.book, { borderTopColor: theme.border }]}>
              <Txt variant="secondary" weight="medium">
                {line.title}
              </Txt>
              <Txt variant="caption" tone="muted">
                {line.age}
              </Txt>
              <Txt variant="caption" tone="muted">
                {line.noVig}
              </Txt>
              <Txt variant="caption">{line.without}</Txt>
              {line.note ? (
                <Txt variant="caption" weight="medium">
                  {line.note}
                </Txt>
              ) : null}
            </View>
          ))}
          <Txt variant="caption" tone="muted">
            {stressFooter(stress, now)}
          </Txt>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  panel: { borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.panel, paddingHorizontal: space[4] },
  toggle: { minHeight: touchTarget, justifyContent: 'center', paddingVertical: space[2] },
  body: { gap: space[2], paddingBottom: space[3] },
  book: { gap: 2, paddingTop: space[2], borderTopWidth: StyleSheet.hairlineWidth },
});
