import { useRouter } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { HelplineCall } from '@/components/help-link';
import { Button } from '@/components/states';
import { Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { useQuiet } from '@/providers/quiet';
import { radius, space } from '@/theme';
import { formatDay } from '@/utils/format';
import {
  QUIET_BANNER,
  QUIET_BETS_ACTION,
  QUIET_END_ACTION,
  QUIET_PLAN_BANNER,
  QUIET_TITLE,
  quietBannerKind,
  quietEnds,
} from '@/utils/quiet';

let endRequests = 0;

/**
 * The actions on the banner and on the paused screen. End Quiet Mode opens the Settings confirm step, the one place a
 * break is ended; it never ends a break by itself. It is offered only for the user's own break.
 */
export function QuietActions({ end }: { end: boolean }) {
  const router = useRouter();
  return (
    <View style={styles.actions}>
      {end ? (
        <Button
          label={QUIET_END_ACTION}
          variant="secondary"
          compact
          accessibilityHint="Opens Settings to confirm."
          // A new `n` each time, so Settings opens the confirm step again even when it is already showing.
          onPress={() =>
            router.push({
              pathname: '/settings',
              params: { quiet: 'end', n: String(++endRequests) },
            })
          }
        />
      ) : null}
      <Button label={QUIET_BETS_ACTION} variant="ghost" compact onPress={() => router.push('/tracker')} />
      <HelplineCall />
    </View>
  );
}

/** The plan's sentence, with its end when it has one. */
export function quietPlanLine(until: string | null): string {
  const ends = quietEnds(until, (iso) => formatDay(iso));
  return ends ? `${QUIET_PLAN_BANNER} ${ends}` : QUIET_PLAN_BANNER;
}

/** The notice at the top of every screen that stays reachable during a break. Nothing while Quiet Mode is off. */
export function QuietBanner() {
  const theme = useTheme();
  const { status, quiet } = useQuiet();
  const kind = quietBannerKind(status, quiet);
  if (!kind || !quiet) return null;
  return (
    <View
      testID="quiet-banner"
      accessible={false}
      accessibilityLabel={QUIET_TITLE}
      style={[styles.banner, { backgroundColor: theme.accentSoft, borderColor: theme.second }]}>
      <Txt variant="secondary" weight="semibold" accessibilityRole="header">
        {kind === 'own' ? QUIET_BANNER : quietPlanLine(quiet.until)}
      </Txt>
      <QuietActions end={kind === 'own'} />
    </View>
  );
}

const styles = StyleSheet.create({
  banner: {
    gap: space[2],
    padding: space[3],
    borderWidth: 1,
    borderRadius: radius.panel,
  },
  actions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: space[2],
  },
});
