import Constants from 'expo-constants';
import { useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { API_URL, getEntitlements } from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { Plan } from '@/api/types';
import { Segmented } from '@/components/choice';
import { ChangePasswordForm, DeleteAccountForm, EmailVerificationStatus, EntitlementsLine } from '@/components/account-forms';
import { CouncilSite, CrisisCall, HelplineCall } from '@/components/help-link';
import {
  NOTIFICATIONS_IN_APP_ONLY,
  NotificationPreferencesForm,
  STAKE_REMINDER_DESCRIPTION,
  StakeReminderForm,
} from '@/components/notification-settings';
import { IMPLIED_NOTE, PROFILE_NOT_LOADED, PROFILE_SYNC_NOTE, ProfileSettingsForm } from '@/components/profile-settings';
import { QuietModeSettings } from '@/components/quiet-mode-settings';
import { Screen } from '@/components/screen';
import { Button, Panel, PanelHeading } from '@/components/states';
import { Num, Txt } from '@/components/text';
import { HELPLINE_ABOUT, HELPLINE_CHAT, HELPLINE_NOT_EMERGENCY, RESPONSIBLE_GAMBLING_LINE } from '@/helpline';
import { useResource } from '@/hooks/use-resource';
import { useTheme } from '@/hooks/use-theme';
import { isReplay, isSynthetic, useMeta } from '@/providers/meta';
import { useFlag } from '@/providers/flags';
import { useOddsFormat } from '@/providers/odds-format';
import { useProfile } from '@/providers/profile';
import { useQuiet } from '@/providers/quiet';
import { openLogin, useSession } from '@/providers/session';
import { fontSize, space } from '@/theme';
import type { OddsFormat } from '@/utils/format';
import { COPY as ONBOARDING_COPY, ONBOARDING_FEATURE } from '@/utils/onboarding';

const FORMATS: readonly { value: OddsFormat; label: string }[] = [
  { value: 'american', label: 'American' },
  { value: 'decimal', label: 'Decimal' },
];
/** Offered only while the `profile_settings` flag is on. */
const FORMATS_WITH_IMPLIED: readonly { value: OddsFormat; label: string }[] = [...FORMATS, { value: 'implied_probability', label: 'Implied %' }];
const FORMATS_NOTE = 'American shows prices like +150 or −110. Decimal shows the same prices as 2.50 or 1.91.';

/** The odds format: on the device, or on the account while the `profile_settings` flag is on and someone is signed in. */
function OddsFormatSetting() {
  const profileFlag = useFlag('profile_settings');
  const profile = useProfile();
  const { format, setFormat, available } = useOddsFormat();
  const where = profile.active ? 'Your choice is saved to your account.' : 'Your choice is saved on this device.';
  return (
    <>
      <Segmented label="Odds format" options={profileFlag ? FORMATS_WITH_IMPLIED : FORMATS} value={format} onChange={setFormat} disabled={!available} />
      {profile.active && profile.status === 'error' ? (
        <View style={styles.block} accessibilityRole="alert">
          <Txt variant="secondary" tone="muted">
            {PROFILE_NOT_LOADED}
          </Txt>
          <Button label="Try again" variant="secondary" accessibilityLabel="Try loading profile settings again" onPress={profile.reload} />
        </View>
      ) : null}
      <Txt variant="caption" tone="muted">
        {profileFlag ? `${FORMATS_NOTE} ${IMPLIED_NOTE} ${where}` : `${FORMATS_NOTE} Your choice is saved on this device.`}
      </Txt>
    </>
  );
}

function DataSource() {
  const theme = useTheme();
  const meta = useMeta();
  // The read is repeated by itself after a failure (see MetaProvider). Once one has failed, this panel keeps
  // saying so until an answer arrives, instead of going back to "Checking" for the length of every retry.
  const [failed, setFailed] = useState(false);
  if (meta.status === 'error' && !failed) setFailed(true);
  if (meta.data && failed) setFailed(false);

  if (meta.status === 'loading' && !failed) {
    return (
      <Txt variant="secondary" tone="muted">
        Checking the data source.
      </Txt>
    );
  }
  if (!meta.data) {
    return (
      <View style={styles.block}>
        <Txt variant="secondary" tone="muted">
          OddVex can&apos;t reach its data service, so the data source is unknown.
        </Txt>
        <Button label="Try again" onPress={meta.reload} />
      </View>
    );
  }
  if (isSynthetic(meta.data)) {
    return (
      <View style={[styles.synthetic, { backgroundColor: theme.warnSoft, borderLeftColor: theme.warn }]}>
        <Txt variant="secondary" tone="warn" weight="semibold">
          Synthetic data — fictional teams, players and sportsbooks
        </Txt>
        {meta.data.notice ? (
          <Txt variant="secondary" tone="muted">
            {meta.data.notice}
          </Txt>
        ) : null}
      </View>
    );
  }
  if (isReplay(meta.data)) {
    return (
      <View style={[styles.synthetic, { backgroundColor: theme.warnSoft, borderLeftColor: theme.warn }]}>
        <Txt variant="secondary" tone="warn" weight="semibold">
          Replay of past games — sportsbooks and prices are simulated
        </Txt>
        {meta.data.notice ? (
          <Txt variant="secondary" tone="muted">
            {meta.data.notice}
          </Txt>
        ) : null}
        {meta.data.attribution ? (
          <Txt variant="secondary" tone="muted">
            {meta.data.attribution}
          </Txt>
        ) : null}
      </View>
    );
  }
  return (
    <Txt variant="secondary" tone="muted">
      Data mode: {meta.data.data_mode}. Provider: {meta.data.provider}.
    </Txt>
  );
}

function Fact({ label, value, plain = false }: { label: string; value: string; plain?: boolean }) {
  return (
    <View style={styles.fact} accessible accessibilityLabel={`${label}: ${value}`}>
      <Txt variant="secondary" tone="muted">
        {label}
      </Txt>
      {plain ? (
        <Txt variant="secondary" selectable style={styles.factValue}>
          {value}
        </Txt>
      ) : (
        <Num size={fontSize.secondary} selectable style={styles.factValue}>
          {value}
        </Num>
      )}
    </View>
  );
}

export const LOG_OUT_EVERYWHERE = 'Logging out ends every session for this account, on every device where it is signed in.';

/** Log out: the API ends every session of the account, then this device forgets the token. */
function LogOut() {
  const session = useSession();
  const [busy, setBusy] = useState(false);
  async function logOut() {
    setBusy(true);
    try {
      await session.logOut();
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button label={busy ? 'Logging out' : 'Log out'} variant="secondary" disabled={busy} onPress={() => void logOut()} />
      <Txt variant="caption" tone="muted">
        {LOG_OUT_EVERYWHERE}
      </Txt>
    </>
  );
}

const PLAN_NAMES: Record<Plan, string> = { free: 'Free', premium: 'Premium' };

function Account() {
  const router = useRouter();
  const session = useSession();
  if (session.status === 'loading') {
    return (
      <Txt variant="secondary" tone="muted">
        Checking your account.
      </Txt>
    );
  }
  if (!session.user) {
    return (
      <View style={styles.block}>
        <Txt variant="secondary" tone="muted">
          You are not logged in. Odds, props and calculators work without an account; the tracker and watchlist need one.
        </Txt>
        <View style={styles.row}>
          <Button label="Log in" variant="secondary" onPress={openLogin} />
          <Button label="Create an account" variant="ghost" onPress={() => router.push('/signup')} />
        </View>
      </View>
    );
  }
  return (
    <View style={styles.block}>
      <Fact label="Name" value={session.user.display_name} plain />
      <Fact label="Email" value={session.user.email} plain />
      <EmailVerificationStatus />
      {session.user.plan ? <Fact label="Plan" value={PLAN_NAMES[session.user.plan]} plain /> : null}
      <EntitlementsLine userId={session.user.id} />
      <LogOut />
    </View>
  );
}

/** F14: the way back into Import-First Setup, only while its flag is on and the account may use it. */
function OnboardingEntry({ userId }: { userId: string }) {
  const on = useFlag('onboarding');
  return on ? <OnboardingLink userId={userId} /> : null;
}

function OnboardingLink({ userId }: { userId: string }) {
  const router = useRouter();
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  if (!mayUse(entitlements.data, ONBOARDING_FEATURE)) return null;
  return <Button label={ONBOARDING_COPY.settingsEntry} variant="secondary" onPress={() => router.push('/welcome')} />;
}

export function SettingsScreen({ confirmQuietEnd = null }: { confirmQuietEnd?: string | null } = {}) {
  const router = useRouter();
  const session = useSession();
  const meta = useMeta();
  const profile = useProfile();
  const { reload: reloadProfile } = profile;
  const { reload: reloadQuiet, active: quietActive } = useQuiet();
  // Settings is a tab and stays mounted, so the account's profile is read again each time it comes into focus, and so
  // is Quiet Mode (F11) while its flag is on.
  useFocusEffect(
    useCallback(() => {
      reloadProfile();
      if (quietActive) reloadQuiet();
    }, [reloadProfile, reloadQuiet, quietActive]),
  );

  return (
    <Screen>
      <Panel>
        <View style={styles.block}>
          <Txt variant="heading" accessibilityRole="header">
            Account
          </Txt>
          <Account />
        </View>
      </Panel>

      <Panel>
        <View style={styles.block}>
          <Txt variant="heading" accessibilityRole="header">
            Odds format
          </Txt>
          <OddsFormatSetting />
        </View>
      </Panel>

      {session.user && profile.active ? (
        <Panel>
          <View style={styles.block}>
            <PanelHeading title="Profile" description={PROFILE_SYNC_NOTE} />
            <ProfileSettingsForm userId={session.user.id} />
            <OnboardingEntry userId={session.user.id} />
          </View>
        </Panel>
      ) : null}

      <Panel>
        <View style={styles.block}>
          <Txt variant="heading" accessibilityRole="header">
            Data source
          </Txt>
          <DataSource />
        </View>
      </Panel>

      <Panel>
        <View style={styles.block}>
          <Txt variant="heading" accessibilityRole="header">
            Responsible gambling
          </Txt>
          <Txt variant="secondary" selectable>
            {RESPONSIBLE_GAMBLING_LINE}
          </Txt>
          <HelplineCall />
          <Txt variant="secondary" tone="muted" selectable>
            {HELPLINE_ABOUT}
          </Txt>
          <Txt variant="secondary" tone="muted" selectable>
            {HELPLINE_NOT_EMERGENCY}
          </Txt>
          <CrisisCall />
          <Txt variant="secondary" tone="muted">
            {HELPLINE_CHAT}
          </Txt>
          <CouncilSite />
        </View>
      </Panel>

      <Panel>
        <View style={styles.block}>
          <PanelHeading title="OddVex AI" description="Answers from OddVex data and its calculation engine, with sources. It doesn't make picks." />
          <Button label="Ask OddVex AI" variant="secondary" onPress={() => router.push('/assistant')} />
        </View>
      </Panel>

      {session.user ? (
        <>
          {/* Quiet Mode (F11): renders nothing while its flag is off, unless the user's own break is still running. */}
          <QuietModeSettings confirmEnd={confirmQuietEnd} />
          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Notifications" description={NOTIFICATIONS_IN_APP_ONLY} />
              <NotificationPreferencesForm userId={session.user.id} />
            </View>
          </Panel>
          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Weekly staking reminder" description={STAKE_REMINDER_DESCRIPTION} />
              <StakeReminderForm userId={session.user.id} />
            </View>
          </Panel>
          <Panel>
            <View style={styles.block}>
              <PanelHeading title="Password" description="Changing it signs out every other device." />
              <ChangePasswordForm />
            </View>
          </Panel>
          <Panel>
            <View style={styles.block}>
              <PanelHeading
                title="Delete account"
                description="Removes your account, every bet you logged and any sync connections. This can't be undone."
              />
              <DeleteAccountForm />
            </View>
          </Panel>
        </>
      ) : null}

      <Panel>
        <View style={styles.block}>
          <Txt variant="heading" accessibilityRole="header">
            About
          </Txt>
          <Fact label="App version" value={Constants.expoConfig?.version ?? 'unknown'} />
          <Fact label="Data service version" value={meta.data?.version ?? 'unknown'} />
          <Fact label="Data service address" value={API_URL} />
        </View>
      </Panel>
    </Screen>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: space[3] },
  synthetic: { gap: space[2], padding: space[3], borderLeftWidth: 3, borderRadius: 6 },
  fact: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', gap: space[3] },
  factValue: { flexShrink: 1, textAlign: 'right' },
});
