import { View, type ViewStyle } from 'react-native';

import { Txt } from '@/components/text';
import { DOLLAR_CAPTION, dollarLines, type Dollars } from '@/utils/dollars';

/**
 * Dollar View (F06): one price restated per $100, as the API computed it. Renders nothing when the answer carries no
 * restatement (the setting is off, or the feature is), so a screen looks exactly as before. Text only; a row that is
 * one accessible element adds `dollarSentence` to its label instead of relying on these children.
 */
export function DollarAmounts({
  dollars,
  fairPrice = false,
  showBasis = true,
  align = 'left',
  style,
}: {
  dollars: Dollars | null | undefined;
  fairPrice?: boolean;
  showBasis?: boolean;
  align?: 'left' | 'right';
  style?: ViewStyle;
}) {
  if (!dollars) return null;
  const lines = dollarLines(dollars, { fairPrice });
  const textAlign = align;
  return (
    <View testID="dollar-amounts" style={style}>
      <Txt variant="caption" style={{ textAlign }}>
        {lines.riskWin}
      </Txt>
      {lines.cost ? (
        <Txt variant="caption" tone="muted" style={{ textAlign }}>
          {lines.cost}
        </Txt>
      ) : null}
      {showBasis && lines.basis ? (
        <Txt variant="caption" tone="muted" style={{ textAlign }}>
          {lines.basis}
        </Txt>
      ) : null}
    </View>
  );
}

/** The screen caption, shown only when the data on screen carries dollar amounts. */
export function DollarCaption({ shown }: { shown: boolean }) {
  if (!shown) return null;
  return (
    <Txt variant="caption" tone="muted" testID="dollar-caption">
      {DOLLAR_CAPTION}
    </Txt>
  );
}

/** Whether any part of an answer carries a restatement. */
export function carriesDollars(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(carriesDollars);
  if (value && typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>).some(([key, item]) => (key.endsWith('dollars') && item != null) || carriesDollars(item));
  }
  return false;
}
