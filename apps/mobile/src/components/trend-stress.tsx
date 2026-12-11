import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { TrendStress } from '@/api/types';
import { Num, Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { fontSize, radius, space, touchTarget } from '@/theme';
import { formatStart } from '@/utils/format';
import { trendStressText } from '@/utils/trend-stress';

/**
 * The trend stress test (F10) under the hit rate: a button that opens the API's figures, its label the API's verdict
 * in words. Renders nothing when the answer has no `trend_stress` member or an unknown verdict.
 */
export function TrendStressPanel({ stress }: { stress?: TrendStress | null }) {
  const theme = useTheme();
  const [open, setOpen] = useState(false);
  if (!stress) return null;
  const text = trendStressText(stress, formatStart(stress.as_of));
  if (!text) return null;
  return (
    <View style={[styles.box, { borderColor: theme.border }]}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        accessibilityLabel={`Trend stress test: ${text.summary}`}
        onPress={() => setOpen((value) => !value)}
        style={styles.toggle}>
        <Txt variant="secondary" weight="medium">
          Trend stress test
        </Txt>
        <Txt variant="secondary">{text.summary}</Txt>
      </Pressable>
      {open ? (
        <View style={[styles.body, { borderTopColor: theme.border }]}>
          {text.rows.map((row) => (
            <View
              key={row.label}
              style={styles.row}
              accessible
              accessibilityLabel={`${row.label}, ${row.over} over of ${row.games} games, ${row.rate}`}>
              <Txt variant="caption" style={styles.grow}>
                {row.label}
              </Txt>
              <Num size={fontSize.secondary} weight="regular">{`${row.over} of ${row.games}`}</Num>
              <Num size={fontSize.secondary} weight="regular">
                {row.rate}
              </Num>
            </View>
          ))}
          {text.lines.map((line) => (
            <Txt key={line} variant="secondary">
              {line}
            </Txt>
          ))}
          <Txt variant="secondary" tone="muted">
            {text.rule}
          </Txt>
          <Txt variant="caption" tone="muted">
            {text.footer}
          </Txt>
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.cell },
  toggle: { minHeight: touchTarget, justifyContent: 'center', paddingHorizontal: space[3], paddingVertical: space[2], gap: 2 },
  body: { borderTopWidth: StyleSheet.hairlineWidth, padding: space[3], gap: space[2] },
  row: { flexDirection: 'row', alignItems: 'center', gap: space[3] },
  grow: { flex: 1 },
});
