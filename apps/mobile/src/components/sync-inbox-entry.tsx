import { useRouter } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { getEntitlements } from '@/api/client';
import { mayUse } from '@/api/entitlements';
import { Button, Panel, PanelHeading } from '@/components/states';
import { useResource } from '@/hooks/use-resource';
import { space } from '@/theme';

/**
 * The tracker's way into the sync inbox (F02). Rendered only while the `sync_inbox` flag is on, so nothing is read
 * for it while the flag is off; shown only when the server says this account may use it (`mayUse`, fail closed).
 */
export function SyncInboxEntry({ userId }: { userId: string }) {
  const router = useRouter();
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  if (!mayUse(entitlements.data, 'sync_inbox')) return null;
  return (
    <Panel>
      <View style={styles.block}>
        <PanelHeading title="Sync inbox" description="Which dates your sync accounts imported, and where the source and your record differ." />
        <Button label="Open sync inbox" variant="secondary" onPress={() => router.push('/inbox')} />
      </View>
    </Panel>
  );
}

const styles = StyleSheet.create({ block: { gap: space[3] } });
