/**
 * Bet tags (F15): the account's tags (create with one-tap suggestions, rename, delete), bulk rules (Premium) and,
 * while the analytics screen is off, "Results by tag". Behind the `bet_tags` flag: while it is off this screen says
 * so and makes no call. CSV export and import are on the web only. The API enforces every limit and plan rule; its
 * message is shown as it is.
 */
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import {
  applyBetTagRule,
  createBetTag,
  createBetTagRule,
  deleteBetTag,
  deleteBetTagRule,
  describeError,
  getBetTagRules,
  getBetTags,
  getEntitlements,
  getTagResults,
  renameBetTag,
} from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { BetTag, BetTagConditions, BetTagRule } from '@/api/types';
import { ExplainExempt, ExplainRoot, useExplainEnabled } from '@/components/explain';
import { Choice, Field } from '@/components/form';
import { Screen } from '@/components/screen';
import { Button, EmptyState, ErrorState, Notice, Panel, PanelHeading, SkeletonCards } from '@/components/states';
import { TagResults, TagResultsFailed } from '@/components/tag-results';
import { Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useFlag, useFlags } from '@/providers/flags';
import { openLogin, useSession } from '@/providers/session';
import { space } from '@/theme';
import { PRIVACY_NOTE, ruleConditions, ruleText, SUGGESTIONS, suggestionText, taggedCount } from '@/utils/bet-tags';

export const TAGS_UNAVAILABLE = 'Bet tags are not available.';

type Act = (action: () => Promise<string>) => Promise<boolean>;

function TagRow({ tag, act, busy }: { tag: BetTag; act: Act; busy: boolean }) {
  const [mode, setMode] = useState<'idle' | 'rename' | 'delete'>('idle');
  const [name, setName] = useState(tag.name);
  return (
    <View style={styles.row} testID="tag-row">
      {mode === 'rename' ? (
        <>
          <Field label={`New name for ${tag.name}`} maxLength={40} autoCapitalize="sentences" value={name} onChangeText={setName} />
          <View style={styles.actions}>
            <Button
              label="Save"
              compact
              disabled={busy}
              onPress={async () => {
                if (await act(async () => (await renameBetTag(tag.id, name), 'Tag renamed.'))) setMode('idle');
              }}
            />
            <Button label="Cancel" variant="ghost" compact onPress={() => setMode('idle')} />
          </View>
        </>
      ) : (
        <>
          <ExplainExempt reason="count">
            <Txt>
              <Txt weight="semibold">{tag.name}</Txt>
              <Txt variant="secondary" tone="muted">{`  ${tag.bet_count} ${tag.bet_count === 1 ? 'bet' : 'bets'}`}</Txt>
            </Txt>
          </ExplainExempt>
          {mode === 'delete' ? (
            <>
              <Txt variant="secondary">{`Delete ${tag.name}? Its bets are kept.`}</Txt>
              <View style={styles.actions}>
                <Button label="Delete tag" variant="danger" compact disabled={busy} onPress={() => act(async () => (await deleteBetTag(tag.id), 'Tag deleted.'))} />
                <Button label="Keep" variant="ghost" compact onPress={() => setMode('idle')} />
              </View>
            </>
          ) : (
            <View style={styles.actions}>
              <Button label="Rename" variant="secondary" compact accessibilityLabel={`Rename ${tag.name}`} onPress={() => setMode('rename')} />
              <Button label="Delete" variant="ghost" compact accessibilityLabel={`Delete ${tag.name}`} onPress={() => setMode('delete')} />
            </View>
          )}
        </>
      )}
    </View>
  );
}

function TagManager({ tags, act, busy }: { tags: readonly BetTag[]; act: Act; busy: boolean }) {
  const [name, setName] = useState('');
  return (
    <Panel>
      <View style={styles.block}>
        <PanelHeading title="Your tags" description={PRIVACY_NOTE} />
        <Field label="New tag" maxLength={40} autoCapitalize="sentences" value={name} onChangeText={setName} />
        <View style={styles.actions}>
          <Txt variant="secondary" tone="muted">
            Suggestions:
          </Txt>
          {SUGGESTIONS.map((suggestion) => (
            <Button key={suggestion} label={suggestion} variant="secondary" compact onPress={() => setName(suggestionText(suggestion))} />
          ))}
        </View>
        <Button
          label="Add tag"
          disabled={busy}
          onPress={async () => {
            if (await act(async () => (await createBetTag(name), 'Tag added.'))) setName('');
          }}
        />
        {tags.map((tag) => (
          <TagRow key={`${tag.id}-${tag.name}`} tag={tag} act={act} busy={busy} />
        ))}
      </View>
    </Panel>
  );
}

const BET_TYPES: readonly { value: NonNullable<BetTagConditions['bet_type']> | ''; label: string }[] = [
  { value: '', label: 'Any' },
  { value: 'straight', label: 'Straight' },
  { value: 'parlay', label: 'Parlay' },
  { value: 'sgp', label: 'Same-game parlay' },
  { value: 'future', label: 'Future' },
];
const SOURCES: readonly { value: NonNullable<BetTagConditions['source']> | ''; label: string }[] = [
  { value: '', label: 'Either way' },
  { value: 'manual', label: 'By hand' },
  { value: 'sync', label: 'By sync' },
];

function RuleManager({ tags, rules, act, busy }: { tags: readonly BetTag[]; rules: readonly BetTagRule[]; act: Act; busy: boolean }) {
  const [tagId, setTagId] = useState(tags[0]?.id ?? '');
  const [text, setText] = useState({ sportsbook: '', sport: '', market: '' });
  const [betType, setBetType] = useState<(typeof BET_TYPES)[number]['value']>('');
  const [source, setSource] = useState<(typeof SOURCES)[number]['value']>('');
  const names = new Map(tags.map((tag) => [tag.id, tag.name]));
  const chosen = tags.some((tag) => tag.id === tagId) ? tagId : (tags[0]?.id ?? '');

  if (tags.length === 0) {
    return (
      <Txt variant="secondary" tone="muted">
        Add a tag first, then a rule that gives it to matching bets.
      </Txt>
    );
  }
  return (
    <>
      <Choice label="Give this tag" options={tags.map((tag) => ({ value: tag.id, label: tag.name }))} value={chosen} onChange={setTagId} />
      <Field label="Sportsbook is" maxLength={80} autoCapitalize="words" value={text.sportsbook} onChangeText={(value) => setText({ ...text, sportsbook: value })} />
      <Field label="Sport is" maxLength={32} value={text.sport} onChangeText={(value) => setText({ ...text, sport: value })} />
      <Field label="A leg's market is" maxLength={40} value={text.market} onChangeText={(value) => setText({ ...text, market: value })} />
      <Choice label="Bet type is" options={BET_TYPES} value={betType} onChange={setBetType} />
      <Choice label="Entered" options={SOURCES} value={source} onChange={setSource} />
      <Txt variant="caption" tone="muted">
        Text matches whatever the case. The rule tags matching past bets now and new synced bets as they arrive.
      </Txt>
      <Button
        label="Add rule"
        disabled={busy}
        onPress={() =>
          act(async () => {
            const created = await createBetTagRule(chosen, ruleConditions({ ...text, bet_type: betType, source }));
            return `Rule added. ${taggedCount(created.applied?.linked ?? 0)}`;
          })
        }
      />
      {rules.map((rule) => (
        <View key={rule.id} style={styles.row} testID="rule-row">
          <ExplainExempt reason="echo">
            <Txt variant="secondary">{`${names.get(rule.tag_id) ?? 'A deleted tag'}: ${ruleText(rule)}`}</Txt>
          </ExplainExempt>
          <View style={styles.actions}>
            <Button label="Apply to past bets" variant="secondary" compact disabled={busy} onPress={() => act(async () => taggedCount((await applyBetTagRule(rule.id)).linked))} />
            <Button label="Delete" variant="ghost" compact accessibilityLabel="Delete rule" disabled={busy} onPress={() => act(async () => (await deleteBetTagRule(rule.id), 'Rule deleted.'))} />
          </View>
        </View>
      ))}
    </>
  );
}

function SignedIn({ userId }: { userId: string }) {
  const { revision, changed } = useSession();
  const analyticsOn = useFlag('tracker_analytics');
  const explain = useExplainEnabled();
  const list = useResource(`bet-tags:${userId}:true`, getBetTags, revision.bets);
  const rules = useResource(`bet-tag-rules:${userId}`, getBetTagRules, revision.bets);
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  const rulesAllowed = mayUse(entitlements.data, 'bet_tags.rules');
  // Results show here only while the analytics screen (their usual place) is off: never on both.
  const resultsAllowed = mayUse(entitlements.data, 'bet_tags.results');
  const resultsHere = resultsAllowed && !analyticsOn;
  const results = useResource(
    `bet-tag-results:${userId}:${resultsHere}`,
    (signal) => (resultsHere ? getTagResults(signal) : Promise.resolve(null)),
    revision.bets,
  );
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'accent' | 'error'; text: string } | null>(null);

  const act: Act = async (action) => {
    setBusy(true);
    setMessage(null);
    try {
      setMessage({ tone: 'accent', text: await action() });
      changed('bets');
      return true;
    } catch (error) {
      setMessage({ tone: 'error', text: describeError(error, "That didn't work. Try again.") });
      return false;
    } finally {
      setBusy(false);
    }
  };
  const reload = () => {
    list.reload();
    rules.reload();
    entitlements.reload();
    results.reload();
  };

  return (
    <Screen refreshing={list.refreshing} onRefresh={reload}>
      <ExplainRoot state={explain}>
        <Txt variant="secondary" tone="muted">
          Label your bets by why you placed them, by hand or with a rule, and see results per label.
        </Txt>
        {message ? (
          <View accessibilityLiveRegion="polite">
            <Notice tone={message.tone} text={message.text} />
          </View>
        ) : null}
        {list.status === 'loading' ? (
          <SkeletonCards label="Loading your tags" />
        ) : list.status === 'error' || !list.data ? (
          <ErrorState error={list.error} onRetry={reload} />
        ) : (
          <>
            {list.error !== undefined ? <Notice text="Couldn't refresh. Showing the last results loaded." /> : null}
            <TagManager tags={list.data.tags} act={act} busy={busy} />
            <Panel>
              <View style={styles.block}>
                <PanelHeading title="Bulk rules" description="Give a tag to every bet that matches, past and newly synced." />
                {rulesAllowed ? (
                  <RuleManager tags={list.data.tags} rules={rules.data ?? []} act={act} busy={busy} />
                ) : (
                  <>
                    <Notice tone="neutral" text="Bulk rules are part of Premium. Rules you made before stay listed and keep their tags on your bets." />
                    {rules.data?.length ? (
                      <ExplainExempt reason="count">
                        <Txt variant="secondary" tone="muted">
                          {rules.data.length === 1 ? '1 rule saved.' : `${rules.data.length} rules saved.`}
                        </Txt>
                      </ExplainExempt>
                    ) : null}
                  </>
                )}
              </View>
            </Panel>
            {results.data ? <TagResults results={results.data} /> : results.status === 'error' ? <TagResultsFailed /> : null}
            {resultsAllowed && !resultsHere ? (
              <Txt variant="secondary" tone="muted">
                Results by tag are on the Analytics screen, with your other breakdowns.
              </Txt>
            ) : null}
            <Txt variant="caption" tone="muted">
              CSV export and import are on the OddVex website.
            </Txt>
          </>
        )}
      </ExplainRoot>
    </Screen>
  );
}

export function TagsScreen() {
  const flags = useFlags();
  const tagsOn = useFlag('bet_tags');
  const session = useSession();
  if (flags.status === 'loading' || session.status === 'loading') {
    return (
      <Screen>
        <SkeletonCards label="Checking your account" count={2} />
      </Screen>
    );
  }
  if (!tagsOn) {
    return (
      <Screen>
        <EmptyState title="Bet tags" body={TAGS_UNAVAILABLE} />
      </Screen>
    );
  }
  if (!session.user) {
    return (
      <Screen>
        <EmptyState title="Log in to tag your bets" body={PRIVACY_NOTE}>
          <Button label="Log in" variant="secondary" onPress={openLogin} />
        </EmptyState>
      </Screen>
    );
  }
  return <SignedIn userId={session.user.id} />;
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  row: { gap: space[2], paddingTop: space[2] },
  actions: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: space[2] },
});
