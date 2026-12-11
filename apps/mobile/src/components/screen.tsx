import type { ReactNode } from 'react';
import { RefreshControl, ScrollView, StyleSheet } from 'react-native';

import { QuietBanner } from '@/components/quiet-banner';
import { useTheme } from '@/hooks/use-theme';
import { space } from '@/theme';

/**
 * The scrolling body of a screen. Insets follow the header and tab bar, the keyboard pushes the content up
 * instead of covering the focused field, and a tap on a button works without first dismissing the keyboard.
 * While Quiet Mode is on (F11) it starts with the Quiet Mode banner; it renders nothing otherwise. The paused screen
 * passes `banner={false}`, so the notice is not repeated there.
 */
export function Screen({
  children,
  refreshing,
  onRefresh,
  banner = true,
}: {
  children: ReactNode;
  refreshing?: boolean;
  onRefresh?: () => void;
  banner?: boolean;
}) {
  const theme = useTheme();
  return (
    <ScrollView
      style={{ backgroundColor: theme.bg }}
      contentContainerStyle={styles.content}
      contentInsetAdjustmentBehavior="automatic"
      automaticallyAdjustKeyboardInsets
      keyboardShouldPersistTaps="handled"
      keyboardDismissMode="interactive"
      refreshControl={
        onRefresh ? <RefreshControl refreshing={Boolean(refreshing)} onRefresh={onRefresh} tintColor={theme.muted} /> : undefined
      }>
      {banner ? <QuietBanner /> : null}
      {children}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  content: { padding: space[4], paddingBottom: space[10], gap: space[4] },
});
