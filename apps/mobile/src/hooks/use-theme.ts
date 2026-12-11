import { useColorScheme } from 'react-native';

import { useProfile } from '@/providers/profile';
import { colors, type ThemeColors } from '@/theme';

/**
 * Dark-first: anything other than an explicit light system setting renders dark. F08: while the account's profile
 * says Clear Mode (the server answers `clear` only while Clear Mode is available), the Clear palette of that scheme.
 * This is the one place that chooses a palette.
 */
export function useTheme(): ThemeColors {
  const light = useColorScheme() === 'light';
  if (useProfile().profile?.display_mode === 'clear') return light ? colors.clearLight : colors.clearDark;
  return light ? colors.light : colors.dark;
}
