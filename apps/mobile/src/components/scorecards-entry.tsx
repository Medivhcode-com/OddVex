import { useRouter } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { Button, Panel } from '@/components/states';
import { Txt } from '@/components/text';
import { space } from '@/theme';

/** The way in from the Tools tab. Rendered only while the `open_scorecards` flag is on. */
export function ScorecardsEntry() {
  const router = useRouter();
  return (
    <Panel>
      <View style={styles.entry}>
        <View style={styles.head}>
          <Txt variant="heading" accessibilityRole="header">
            Scorecards
          </Txt>
          <Txt variant="secondary" tone="muted">
            A public record of every value flag, and how each flagged price compared with the closing line. A description of the past, not a prediction.
          </Txt>
        </View>
        <Button label="Open scorecards" variant="secondary" onPress={() => router.push('/scorecards')} />
      </View>
    </Panel>
  );
}

const styles = StyleSheet.create({ head: { gap: 2 }, entry: { gap: space[3] } });
