import { useRouter } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { getEntitlements } from '@/api/client';
import { mayUse } from '@/api/entitlements';
import { Button, Panel, PanelHeading } from '@/components/states';
import { useResource } from '@/hooks/use-resource';
import { space } from '@/theme';

/**
 * The tracker's way into the Leak Report (F03). Rendered only while the `leak_report` and `snapshot_archive` flags
 * are on, so nothing is read for it while either is off; shown only when the server says this account may use it
 * (`mayUse`, fail closed).
 */
export function LeakReportEntry({ userId }: { userId: string }) {
  const router = useRouter();
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  if (!mayUse(entitlements.data, 'leak_report')) return null;
  return (
    <Panel>
      <View style={styles.block}>
        <PanelHeading title="Leak Report" description="What your bets cost beyond the vig this week, from your own bets and the price archive." />
        <Button label="Open Leak Report" variant="secondary" onPress={() => router.push('/leak-report')} />
      </View>
    </Panel>
  );
}

const styles = StyleSheet.create({ block: { gap: space[3] } });
