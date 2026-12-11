import { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Pressable, StyleSheet, View } from 'react-native';

import { setQuietMode } from '@/api/client';
import type { QuietMode } from '@/api/types';
import { quietPlanLine } from '@/components/quiet-banner';
import { Button, Panel, PanelHeading } from '@/components/states';
import { Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { useProfile } from '@/providers/profile';
import { useQuiet } from '@/providers/quiet';
import { radius, space, touchTarget } from '@/theme';
import { formatDay } from '@/utils/format';
import {
  QUIET_END_ACTION,
  QUIET_END_ONLY,
  QUIET_END_QUESTION,
  QUIET_ENDED,
  QUIET_KEEP_ACTION,
  QUIET_LOADING,
  QUIET_NOT_CHANGED,
  QUIET_NOT_LOADED,
  QUIET_OFF_STATUS,
  QUIET_SETTINGS_TEXT,
  QUIET_TITLE,
  quietPanelKind,
  quietSince,
} from '@/utils/quiet';

/** The confirm step: the only place a break is ended. "Keep it on" comes first and takes the screen reader's focus. */
function EndConfirm({ busy, onKeep, onEnd }: { busy: boolean; onKeep: () => void; onEnd: () => void }) {
  const theme = useTheme();
  const keep = useRef<React.ComponentRef<typeof View>>(null);
  useEffect(() => {
    if (keep.current) AccessibilityInfo.sendAccessibilityEvent(keep.current, 'focus');
  }, []);
  return (
    <View testID="quiet-confirm" style={[styles.confirm, { borderColor: theme.borderStrong }]}>
      <Txt variant="secondary">{QUIET_END_QUESTION}</Txt>
      <View style={styles.row}>
        <View ref={keep} collapsable={false}>
          <Button label={QUIET_KEEP_ACTION} onPress={onKeep} disabled={busy} compact />
        </View>
        <Button label={QUIET_END_ACTION} variant="secondary" onPress={onEnd} disabled={busy} compact />
      </View>
    </View>
  );
}

/**
 * The Quiet Mode panel in Settings (F11). While `quiet_mode` reads as on: a switch for the user's own break (turning it on
 * sends `{on: true}`; turning it off opens the confirm step). While it is off, or its read failed, but the profile says the
 * user's own break is running: only "Quiet Mode is on." and End Quiet Mode, so a break can always be ended. Otherwise nothing, the screen as
 * before F11. `confirmEnd` changes each time the banner's End Quiet Mode is pressed, and opens the confirm step.
 */
export function QuietModeSettings({ confirmEnd = null }: { confirmEnd?: string | null }) {
  const theme = useTheme();
  const quietValue = useQuiet();
  const profile = useProfile();
  const profileQuiet = profile.profile?.quiet ?? null;
  const kind = quietPanelKind(quietValue.status, profileQuiet);
  const quiet: QuietMode | null = quietValue.quiet;
  const own = kind === 'full' ? Boolean(quiet?.own_break) : kind === 'end_only';
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ended, setEnded] = useState(false);

  // Opened from the banner or the paused screen: show the confirm step straight away (once the break is known).
  const [seenRequest, setSeenRequest] = useState<string | null>(null);
  if (confirmEnd !== seenRequest && kind !== 'loading') {
    setSeenRequest(confirmEnd);
    if (confirmEnd && own) setConfirming(true);
  }

  async function send(on: boolean) {
    setBusy(true);
    setError(null);
    try {
      const answer = await setQuietMode(on);
      setConfirming(false);
      if (kind === 'end_only') {
        setEnded(true);
        profile.reload();
        // While the flag is on (the read had failed), read Quiet Mode again; with the flag off this does nothing.
        quietValue.reload();
      } else {
        quietValue.apply(answer);
      }
    } catch {
      setError(QUIET_NOT_CHANGED);
    } finally {
      setBusy(false);
    }
  }

  if (kind === 'none' && !ended) return null;

  if (kind === 'end_only' || (kind === 'none' && ended)) {
    return (
      <Panel>
        <View testID="quiet-end-only" style={styles.block}>
          <PanelHeading title={QUIET_TITLE} />
          <Txt variant="secondary" accessibilityLiveRegion="polite">
            {ended ? QUIET_ENDED : QUIET_END_ONLY}
          </Txt>
          {!ended && !confirming ? (
            <Button label={QUIET_END_ACTION} variant="secondary" onPress={() => setConfirming(true)} disabled={busy} />
          ) : null}
          {!ended && confirming ? <EndConfirm busy={busy} onKeep={() => setConfirming(false)} onEnd={() => void send(false)} /> : null}
          {error ? (
            <Txt variant="secondary" tone="error" accessibilityRole="alert">
              {error}
            </Txt>
          ) : null}
        </View>
      </Panel>
    );
  }

  const status =
    kind === 'error'
      ? QUIET_NOT_LOADED
      : kind === 'loading'
        ? QUIET_LOADING
        : own
          ? quietSince(quiet?.since ?? null, (iso) => formatDay(iso))
          : QUIET_OFF_STATUS;
  const disabled = busy || kind !== 'full';
  return (
    <Panel>
      <View testID="quiet-panel" style={styles.block}>
        <PanelHeading title={QUIET_TITLE} description={QUIET_SETTINGS_TEXT.join(' ')} />
        <View style={styles.switchRow}>
          <Txt>{QUIET_TITLE}</Txt>
          <Pressable
            testID="quiet-switch"
            accessibilityRole="switch"
            accessibilityLabel={QUIET_TITLE}
            accessibilityHint={status}
            accessibilityState={{ checked: own, disabled }}
            disabled={disabled}
            onPress={() => (own ? setConfirming(true) : void send(true))}
            style={[
              styles.switch,
              {
                backgroundColor: own ? theme.accent : theme.raised,
                borderColor: own ? theme.accent : theme.borderStrong,
              },
              disabled && styles.disabled,
            ]}>
            <Txt variant="secondary" weight="semibold" tone={own ? 'accentInk' : 'text'}>
              {own ? 'On' : 'Off'}
            </Txt>
          </Pressable>
        </View>
        <Txt variant="secondary" tone="muted" accessibilityLiveRegion="polite">
          {status}
        </Txt>
        {quiet?.plan_break ? <Txt variant="secondary">{quietPlanLine(quiet.until)}</Txt> : null}
        {confirming && own ? <EndConfirm busy={busy} onKeep={() => setConfirming(false)} onEnd={() => void send(false)} /> : null}
        {error ? (
          <Txt variant="secondary" tone="error" accessibilityRole="alert">
            {error}
          </Txt>
        ) : null}
      </View>
    </Panel>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: space[2] },
  switchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: space[3],
  },
  switch: {
    minHeight: touchTarget,
    minWidth: 72,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderRadius: radius.pill,
    paddingHorizontal: space[3],
  },
  disabled: { opacity: 0.6 },
  confirm: {
    gap: space[3],
    padding: space[3],
    borderWidth: 1,
    borderRadius: radius.cell,
  },
});
