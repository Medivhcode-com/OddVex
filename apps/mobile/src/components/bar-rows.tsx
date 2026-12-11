import { StyleSheet, View } from 'react-native';

import { ExplainExempt, FigureLine, useExplainOn, type FigureParts } from '@/components/explain';
import { Num, Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { fontSize, radius, space } from '@/theme';

export type BarRow = {
  key: string;
  label: string;
  count: number;
  detail: string;
  /** The detail with its figures explainable (F07), shown instead of `detail` while explanations are on. */
  figures?: FigureParts;
};

/**
 * Labelled bars drawn from plain views. The bar's length is the row's count against the largest count in the
 * list, which is layout only; every value is also written out as text, so nothing depends on the bar or on
 * color. Each row is read out as one phrase.
 */
export function BarRows({ label, rows }: { label: string; rows: readonly BarRow[] }) {
  const theme = useTheme();
  const largest = Math.max(1, ...rows.map((row) => row.count));
  const explaining = useExplainOn();
  return (
    <View accessibilityLabel={label} style={styles.rows}>
      {rows.map((row) => {
        // With explanations on, each figure is its own button, so the row is not read as one phrase.
        const figures = explaining ? row.figures : undefined;
        return (
        <View
          key={row.key}
          accessible={!figures}
          accessibilityLabel={figures ? undefined : `${row.label}: ${row.detail}`}
          style={styles.row}>
          {/* A group's name ("-200 to -101", "2026-02") names the group; it is not a figure. */}
          <ExplainExempt reason="identifier">
            <Txt variant="secondary" weight="medium">
              {row.label}
            </Txt>
          </ExplainExempt>
          <View style={[styles.track, { backgroundColor: theme.raised }]}>
            <View style={[styles.bar, { backgroundColor: theme.second, width: `${Math.round((row.count / largest) * 100)}%` }]} />
          </View>
          {figures ? (
            <FigureLine parts={figures} />
          ) : (
            <Num size={fontSize.caption} tone="muted" weight="regular">
              {row.detail}
            </Num>
          )}
        </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  rows: { gap: space[3] },
  row: { gap: space[1] },
  track: { height: 8, borderRadius: radius.cell, overflow: 'hidden' },
  bar: { height: 8, borderRadius: radius.cell },
});
