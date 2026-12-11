import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { getEntitlements, getProfileOptions } from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { ProfileOptions, ProfileState } from '@/api/types';
import { Choice, Field, SwitchRow } from '@/components/form';
import { Button, Notice } from '@/components/states';
import { Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useProfile } from '@/providers/profile';
import { space } from '@/theme';
import { formatMoney } from '@/utils/format';
import { withBook } from '@/utils/profile';

export const PROFILE_SYNC_NOTE = 'Saved to your account. A change shows on your other devices the next time they open OddVex or return to it.';
export const PROFILE_NOT_LOADED = 'Profile settings could not be loaded. Try again.';
export const STATE_NOTE =
  'Used to hide features that depend on state rules. OddVex does not check your location, and choosing a state does not mean sports betting is legal there.';
export const NO_STATE_NOTE = 'No state is set, so features that depend on state rules stay hidden.';
export const IMPLIED_NOTE = "Implied % is 1 divided by the decimal price. It includes the sportsbook's margin, so it is not the chance of winning.";
export const UNIT_SIZE_NOTE = 'Your usual stake, in US dollars. It is not a limit, and OddVex never places a bet.';
export const DOLLAR_VIEW_NOTE =
  'Shows every price on the odds, value, prop, tracker and calculator screens as dollars risked and won per $100, and the expected cost against a fair price. The fair price is a consensus estimate of the sportsbooks, or the figures you enter, not a prediction.';
/**
 * F08 Clear Mode: the switch has the web's label. The note says what Clear Mode does in this app: prices change only
 * when the user refreshes, so this app speaks no updates (the web's note names the screens that do).
 */
export const CLEAR_MODE_LABEL = 'Clear Mode';
export const CLEAR_MODE_NOTE = 'Higher contrast, and best and stale prices spelled out. Prices here change only when you refresh, so nothing is spoken by itself.';
export const CLEAR_MODE_NOT_AVAILABLE = 'Clear Mode is not available right now.';

function stateName(options: ProfileOptions | undefined, code: ProfileState): string {
  if (code === 'unknown') return 'Not set';
  return options?.states.find((state) => state.code === code)?.name ?? code;
}

/**
 * F08 Clear Mode's switch. Turning it on needs the server to list `clear` (the caller checks) and the entitlements
 * document to say yes. While the profile is in Clear Mode the switch is always shown, so a user can leave it even when
 * the entitlements or the options could not be read: the server answers `clear` only while Clear Mode is available.
 */
function ClearModeSwitch({ userId, on }: { userId: string; on: boolean }) {
  const profile = useProfile();
  // The same cache key as the account panel, so the document is read once.
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  if (!on && !mayUse(entitlements.data, 'clear_mode')) return null;
  return (
    <View>
      <SwitchRow
        label={CLEAR_MODE_LABEL}
        value={on}
        onChange={(next) => profile.update({ display_mode: next ? 'clear' : 'standard' }, CLEAR_MODE_NOT_AVAILABLE)}
      />
      <Txt variant="caption" tone="muted">
        {CLEAR_MODE_NOTE}
      </Txt>
    </View>
  );
}

/**
 * State, sportsbooks and unit size, read from and saved to the account (P0.4). Each control sends only its own field,
 * never the whole form, so a stale screen cannot overwrite what another device changed in a different field.
 */
export function ProfileSettingsForm({ userId }: { userId: string }) {
  const profile = useProfile();
  const options = useResource(`profile-options:${userId}`, getProfileOptions);
  const [choosingState, setChoosingState] = useState(false);
  const [amount, setAmount] = useState('');
  const [amountError, setAmountError] = useState<string | null>(null);
  const doc = profile.profile;
  // Dollar View (F06) is offered only when the server allows it (the document the account panel reads). It is asked
  // only while the profile holds the setting, which it does only while the `dollar_view` flag is on, so with the flag
  // off this screen sends nothing new.
  const offered = typeof doc?.dollar_view === 'boolean';
  const entitlements = useResource(`entitlements:${userId}:${offered ? 'dollar-view' : 'off'}`, (signal) =>
    offered ? getEntitlements(signal) : Promise.resolve(null),
  );

  if (!doc) {
    return profile.status === 'error' ? (
      <View style={styles.block} accessibilityRole="alert">
        <Txt variant="secondary" tone="muted">
          {PROFILE_NOT_LOADED}
        </Txt>
        <Button label="Try again" variant="secondary" accessibilityLabel="Try loading profile settings again" onPress={profile.reload} />
      </View>
    ) : (
      <Txt variant="secondary" tone="muted" accessibilityLiveRegion="polite">
        Loading your profile settings.
      </Txt>
    );
  }

  const stateOptions: { value: ProfileState; label: string }[] = [
    { value: 'unknown', label: 'Not set' },
    ...(options.data?.states ?? []).map((state) => ({ value: state.code as ProfileState, label: state.name })),
  ];

  function saveAmount() {
    const text = amount.trim().replace(/[$,]/g, '');
    const value = Number(text);
    if (text === '' || !Number.isFinite(value) || value <= 0) return setAmountError('Enter an amount greater than zero.');
    if (value > 1_000_000) return setAmountError('Enter an amount of $1,000,000 or less.');
    setAmountError(null);
    profile.update({ unit_size: value });
    setAmount('');
  }

  return (
    <View style={styles.block}>
      {/* F08: when the server lists Clear Mode (the switch also needs the plan to include it), or the profile is in it. */}
      {options.data?.display_modes.includes('clear') || doc.display_mode === 'clear' ? (
        <ClearModeSwitch userId={userId} on={doc.display_mode === 'clear'} />
      ) : null}
      <View style={styles.block}>
        <Txt variant="secondary" weight="medium">
          State: {stateName(options.data, doc.state)}
        </Txt>
        <Txt variant="caption" tone="muted">
          {doc.state === 'unknown' ? `${NO_STATE_NOTE} ${STATE_NOTE}` : STATE_NOTE}
        </Txt>
        <Button
          label={choosingState ? 'Close the list' : 'Change state'}
          variant="secondary"
          disabled={!options.data}
          onPress={() => setChoosingState((open) => !open)}
        />
        {choosingState && options.data ? (
          <Choice
            label="State"
            options={stateOptions}
            value={doc.state}
            onChange={(state) => {
              setChoosingState(false);
              if (state !== doc.state) profile.update({ state });
            }}
          />
        ) : null}
      </View>

      {typeof doc.dollar_view === 'boolean' && mayUse(entitlements.data, 'dollar_view') ? (
        <View>
          <SwitchRow label="Dollar View" value={doc.dollar_view} onChange={(on) => profile.update({ dollar_view: on })} />
          <Txt variant="caption" tone="muted">
            {DOLLAR_VIEW_NOTE}
          </Txt>
        </View>
      ) : null}

      <View>
        <Txt variant="secondary" weight="medium" accessibilityRole="header">
          Sportsbooks you use
        </Txt>
        {options.data ? (
          options.data.books.map((book) => (
            <SwitchRow
              key={book.key}
              label={book.name}
              value={doc.books_held.includes(book.key)}
              onChange={(on) => profile.update({ books_held: withBook(doc.books_held, book.key, on) })}
            />
          ))
        ) : options.status === 'error' ? (
          <Button label="Try again" variant="secondary" accessibilityLabel="Try loading the sportsbooks again" onPress={options.reload} />
        ) : (
          <Txt variant="secondary" tone="muted">
            Loading the sportsbooks.
          </Txt>
        )}
      </View>

      <View style={styles.block}>
        <Txt variant="secondary">{doc.unit_size === null ? 'No unit size is set.' : `Your unit size is ${formatMoney(doc.unit_size)}.`}</Txt>
        <Field
          label="Unit size ($)"
          hint={UNIT_SIZE_NOTE}
          mono
          placeholder="25"
          keyboardType="decimal-pad"
          value={amount}
          onChangeText={setAmount}
          error={amountError}
        />
        <View style={styles.row}>
          <Button label="Save unit size" onPress={saveAmount} />
          {doc.unit_size !== null ? (
            <Button label="Clear" variant="secondary" accessibilityLabel="Clear the unit size" onPress={() => profile.update({ unit_size: null })} />
          ) : null}
        </View>
      </View>

      {profile.saveError ? <Notice tone="error" text={profile.saveError} /> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: space[3] },
});
