import { useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import {
  ApiError,
  confirmOnboarding,
  createSyncConnection,
  describeError,
  getEntitlements,
  getProfileOptions,
  getSyncConnections,
  getSyncProviders,
  proposeOnboarding,
  runSync,
} from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { OnboardingProposal, OnboardingProposalRequest } from '@/api/types';
import { Choice, Field, SwitchRow } from '@/components/form';
import { Screen } from '@/components/screen';
import { Button, Notice, Panel, PanelHeading } from '@/components/states';
import { Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useFlags } from '@/providers/flags';
import { useProfile } from '@/providers/profile';
import { useSession } from '@/providers/session';
import { space } from '@/theme';
import {
  booksHeldNote,
  confirmBody,
  COPY,
  initialReview,
  moreNote,
  ONBOARDING_FEATURE,
  saveLabel,
  teamsWatchedNote,
  toggle,
  unitSource,
  type Review,
} from '@/utils/onboarding';

type Step = 'start' | 'import' | 'review';

/**
 * Import-First Setup (F14): connect the mock sportsbook account or paste one slip, review the suggestions, save the
 * ones chosen. Before Save the only requests are reads, the existing sync connect and import, and the proposal, which
 * writes nothing. The review form is its own state with no autosave: nothing goes through the profile provider's
 * `update` or the watchlist's follow. Save sends exactly what is on or changed (`confirmBody`), or nothing, then
 * reads the profile again, tells the session the watchlist changed (F04's Today refetches) and opens Games.
 */
export function WelcomeScreen() {
  const router = useRouter();
  const session = useSession();
  const flags = useFlags();
  const userId = session.user?.id ?? null;
  const on = flags.isOn('onboarding') && flags.isOn('profile_settings') && userId !== null;
  const entitlements = useResource(`entitlements:${userId ?? 'none'}`, (signal) =>
    userId ? getEntitlements(signal) : Promise.resolve(null),
  );
  const allowed = mayUse(entitlements.data, ONBOARDING_FEATURE);
  const decided = flags.status !== 'loading' && (!on || entitlements.data !== undefined || entitlements.error !== undefined);
  const leave = decided && (!on || !allowed);

  useEffect(() => {
    if (leave) router.replace('/');
  }, [leave, router]);

  if (!on || !allowed || userId === null) return null;
  return <Welcome userId={userId} saveText={saveLabel(flags.isOn('today'))} />;
}

function Welcome({ userId, saveText }: { userId: string; saveText: string }) {
  const router = useRouter();
  const session = useSession();
  const profile = useProfile();
  const providers = useResource(`sync-providers:${userId}`, getSyncProviders);
  const options = useResource(`profile-options:${userId}`, getProfileOptions);
  const [step, setStep] = useState<Step>('start');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [connectionId, setConnectionId] = useState<string | null>(null);
  const [slip, setSlip] = useState('');
  const [proposal, setProposal] = useState<OnboardingProposal | null>(null);
  const [review, setReview] = useState<Review | null>(null);
  const [choosingState, setChoosingState] = useState(false);
  const provider = providers.data?.[0];
  const stored = profile.profile;

  async function propose(body: OnboardingProposalRequest) {
    if (!stored) throw new Error('profile not loaded');
    const answer = await proposeOnboarding(body);
    setProposal(answer);
    setReview(initialReview(answer, stored));
    setStep('review');
  }

  async function connectAndImport() {
    if (!provider) return;
    setBusy(true);
    setError(null);
    setStep('import');
    setStatus('Connecting and importing.');
    try {
      let id = connectionId;
      if (id === null) {
        try {
          id = (await createSyncConnection(provider.key)).id;
        } catch (caught) {
          if (!(caught instanceof ApiError && caught.status === 409 && caught.code === 'already_connected')) throw caught;
          const existing = (await getSyncConnections()).find((c) => c.provider === provider.key);
          if (!existing) throw caught;
          id = existing.id;
        }
        setConnectionId(id);
      }
      const run = await runSync(id);
      if (run.status === 'failed') {
        setStatus(null);
        setError(`The import failed${run.retryable ? ' and can be retried' : ''}: ${run.error_message ?? 'no detail given'}.`);
        return;
      }
      setStatus(`Import finished. ${run.imported_count} new ${run.imported_count === 1 ? 'bet' : 'bets'} imported.`);
      await propose({ source: 'bets' });
    } catch (caught) {
      setStatus(null);
      setError(describeError(caught, 'The import did not finish. Try again.'));
    } finally {
      setBusy(false);
    }
  }

  async function readSlip() {
    if (!slip.trim()) return setError('Paste the text of one bet slip.');
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      await propose({ source: 'slip', text: slip });
    } catch (caught) {
      setError(describeError(caught, 'The slip could not be read. Try again.'));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!review || !stored) return;
    const out = confirmBody(review, stored);
    if ('error' in out) return setError(out.error);
    setError(null);
    if (out.body === null) {
      router.replace('/');
      return;
    }
    setBusy(true);
    setStatus(COPY.saving);
    try {
      await confirmOnboarding(out.body);
      profile.reload();
      session.changed('watchlist');
      router.replace('/');
    } catch (caught) {
      setStatus(null);
      setError(describeError(caught, 'Nothing was saved. Try again.'));
      setBusy(false);
    }
  }

  const live = (
    <View accessibilityLiveRegion="polite" style={styles.block}>
      {status ? (
        <Txt variant="secondary" tone="muted">
          {status}
        </Txt>
      ) : null}
      {error ? <Notice tone="error" text={error} /> : null}
    </View>
  );

  if (step === 'review' && proposal && review && stored) {
    const bookOrder = proposal.books.map((b) => b.key);
    const teamOrder = proposal.teams.map((t) => t.team_id);
    const stateOptions = [
      { value: 'unknown' as Review['state'], label: 'Prefer not to say' },
      ...(options.data?.states ?? []).map((s) => ({ value: s.code as Review['state'], label: s.name })),
    ];
    const stateName = stateOptions.find((o) => o.value === review.state)?.label ?? review.state;
    const notes = (items: (string | null)[]) =>
      items
        .filter((note): note is string => Boolean(note))
        .map((note) => (
          <Txt key={note} variant="caption" tone="muted">
            {note}
          </Txt>
        ));
    return (
      <Screen>
        <Panel>
          <View style={styles.block}>
            <PanelHeading title={COPY.reviewTitle} description={COPY.reviewIntro} />

            <View style={styles.block}>
              <Txt variant="secondary" weight="medium" accessibilityRole="header">
                {COPY.stateLegend}
              </Txt>
              <Txt variant="secondary">{stateName}</Txt>
              <Txt variant="caption" tone="muted">
                {proposal.state.reason_text} {COPY.stateNote}
              </Txt>
              <Button
                label={choosingState ? 'Close the list' : 'Change state'}
                variant="secondary"
                disabled={!options.data}
                onPress={() => setChoosingState((open) => !open)}
              />
              {choosingState && options.data ? (
                <Choice
                  label={COPY.stateLegend}
                  options={stateOptions}
                  value={review.state}
                  onChange={(state) => {
                    setChoosingState(false);
                    setReview({ ...review, state });
                  }}
                />
              ) : null}
            </View>

            <View>
              <Txt variant="secondary" weight="medium" accessibilityRole="header">
                {COPY.booksLegend}
              </Txt>
              {proposal.books.length === 0 ? (
                <Txt variant="caption" tone="muted">
                  {COPY.noBooks}
                </Txt>
              ) : null}
              {proposal.books.map((book) => (
                <SwitchRow
                  key={book.key}
                  label={book.name}
                  value={review.books.includes(book.key)}
                  onChange={(value) => setReview({ ...review, books: toggle(review.books, book.key, value, bookOrder) })}
                />
              ))}
              {notes([booksHeldNote(proposal.books_already_held), moreNote(proposal.books_more, 'sportsbook', 'sportsbooks')])}
              {proposal.unmatched_sportsbooks.length ? (
                <Txt variant="caption" tone="muted">
                  Not listed by OddVex: {proposal.unmatched_sportsbooks.map((b) => `${b.name} (${b.bets} ${b.bets === 1 ? 'bet' : 'bets'})`).join(', ')}.
                </Txt>
              ) : null}
            </View>

            <View>
              <Txt variant="secondary" weight="medium" accessibilityRole="header">
                {COPY.teamsLegend}
              </Txt>
              {proposal.teams.length === 0 ? (
                <Txt variant="caption" tone="muted">
                  {COPY.noTeams}
                </Txt>
              ) : null}
              {proposal.teams.map((team) => (
                <SwitchRow
                  key={team.team_id}
                  label={`${team.name} (${team.league.toUpperCase()})`}
                  value={review.teams.includes(team.team_id)}
                  onChange={(value) => setReview({ ...review, teams: toggle(review.teams, team.team_id, value, teamOrder) })}
                />
              ))}
              {notes([teamsWatchedNote(proposal.teams_already_watched), moreNote(proposal.teams_more, 'team', 'teams')])}
            </View>

            <Field
              label={COPY.unitLabel}
              hint={`${unitSource(proposal.unit_size, proposal.source)} ${proposal.unit_size.method} ${COPY.unitEmpty}`}
              mono
              keyboardType="decimal-pad"
              value={review.unit}
              onChangeText={(unit) => setReview({ ...review, unit })}
            />

            <Button label={busy ? COPY.saving : saveText} onPress={save} disabled={busy} />
            <Button label={COPY.skip} variant="ghost" onPress={() => router.replace('/')} disabled={busy} />
            {live}
          </View>
        </Panel>
      </Screen>
    );
  }

  if (step === 'import') {
    return (
      <Screen>
        <Panel>
          <View style={styles.block}>
            <PanelHeading title={COPY.importTitle} />
            {live}
            {error ? (
              <>
                <Button label="Retry" onPress={connectAndImport} disabled={busy} />
                <Button
                  label="Back"
                  variant="secondary"
                  onPress={() => {
                    setError(null);
                    setStep('start');
                  }}
                  disabled={busy}
                />
                <Button label={COPY.skip} variant="ghost" onPress={() => router.replace('/')} disabled={busy} />
              </>
            ) : null}
          </View>
        </Panel>
      </Screen>
    );
  }

  return (
    <Screen>
      <Txt variant="secondary" tone="muted">
        {COPY.intro}
      </Txt>
      {provider ? (
        <Panel>
          <View style={styles.block}>
            <PanelHeading title={COPY.connectTitle} description={provider.description} />
            <Button label={`${COPY.connectAction} (${provider.name})`} onPress={connectAndImport} disabled={busy || !stored} />
          </View>
        </Panel>
      ) : null}
      <Panel>
        <View style={styles.block}>
          <PanelHeading title={COPY.pasteTitle} />
          <Field label="Bet slip" hint={COPY.pasteHint} multiline maxLength={4000} value={slip} onChangeText={setSlip} />
          <Button label={busy ? 'Reading' : COPY.pasteAction} variant="secondary" onPress={readSlip} disabled={busy || !stored} />
        </View>
      </Panel>
      <Button label={COPY.skip} variant="ghost" onPress={() => router.replace('/')} disabled={busy} />
      {live}
    </Screen>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
});
