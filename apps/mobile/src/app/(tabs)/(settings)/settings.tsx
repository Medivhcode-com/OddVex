import { useLocalSearchParams } from 'expo-router';

import { SettingsScreen } from '@/screens/settings';

export default function SettingsRoute() {
  // `quiet=end` (with a new `n` each time) comes from Quiet Mode's End Quiet Mode, and opens its confirm step (F11).
  const { quiet, n } = useLocalSearchParams<{ quiet?: string; n?: string }>();
  return <SettingsScreen confirmQuietEnd={quiet === 'end' ? (n ?? 'end') : null} />;
}
