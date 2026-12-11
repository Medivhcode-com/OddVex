import { StyleSheet, View } from 'react-native';

import { QuietActions, quietPlanLine } from '@/components/quiet-banner';
import { Screen } from '@/components/screen';
import { Panel } from '@/components/states';
import { Txt } from '@/components/text';
import { useQuiet } from '@/providers/quiet';
import { space } from '@/theme';
import { QUIET_PAUSED_TEXT, QUIET_PAUSED_TITLE } from '@/utils/quiet';

/** What a hidden screen shows while Quiet Mode is on (F11), in its place: the screen has not mounted and fetched nothing. */
export function QuietScreen() {
  const { quiet } = useQuiet();
  const own = quiet?.own_break ?? false;
  return (
    <Screen banner={false}>
      <Panel>
        <View testID="quiet-screen" style={styles.block}>
          <Txt variant="title" accessibilityRole="header">
            {QUIET_PAUSED_TITLE}
          </Txt>
          <Txt variant="secondary" tone="muted">
            {QUIET_PAUSED_TEXT}
          </Txt>
          {quiet && !own ? <Txt variant="secondary">{quietPlanLine(quiet.until)}</Txt> : null}
          <QuietActions end={own} />
        </View>
      </Panel>
    </Screen>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
});
