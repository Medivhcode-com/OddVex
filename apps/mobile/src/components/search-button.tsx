import { useRouter } from 'expo-router';
import { Pressable, StyleSheet, View } from 'react-native';

import { useTheme } from '@/hooks/use-theme';
import { useFlag } from '@/providers/flags';
import { radius, touchTarget } from '@/theme';

/** A magnifying glass drawn from plain views (a ring and a handle), so no icon dependency is needed. */
function SearchIcon({ color }: { color: string }) {
  return (
    <View accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={styles.icon}>
      <View style={[styles.ring, { borderColor: color }]} />
      <View style={[styles.handle, { backgroundColor: color }]} />
    </View>
  );
}

/** Header button that opens market search (F13). Not rendered while the `market_search` flag is off. */
export function SearchButton() {
  const theme = useTheme();
  const router = useRouter();
  const on = useFlag('market_search');
  if (!on) return null;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Search markets"
      accessibilityHint="Opens market search"
      onPress={() => router.push('/search')}
      style={({ pressed }) => [styles.button, pressed && styles.pressed]}>
      <SearchIcon color={theme.text} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  button: { minWidth: touchTarget, minHeight: touchTarget, alignItems: 'center', justifyContent: 'center', borderRadius: radius.cell },
  pressed: { opacity: 0.6 },
  icon: { width: 20, height: 20 },
  ring: { position: 'absolute', left: 1, top: 1, width: 13, height: 13, borderRadius: 7, borderWidth: 2 },
  handle: { position: 'absolute', left: 13, top: 12, width: 2, height: 8, borderRadius: 1, transform: [{ rotate: '-45deg' }] },
});
