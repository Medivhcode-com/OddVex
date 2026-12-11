import { useRouter } from 'expo-router';
import { useRef, useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';

import { describeError, isFeatureDisabled, searchMarkets } from '@/api/client';
import type { SearchChoice, SearchRefine, SearchResult } from '@/api/types';
import { CrisisCall, CrisisText, EmergencyCall, HelplineCall, HelplineText } from '@/components/help-link';
import { Screen } from '@/components/screen';
import { Button, FeatureUnavailable, Notice, SkeletonCards } from '@/components/states';
import { Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { useFlags } from '@/providers/flags';
import { fontSize, radius, space, touchTarget } from '@/theme';
import { appRoute } from '@/utils/routes';

export const SEARCH_INTRO =
  'Type a player or a team and a market, such as a player’s name and points, or two teams and spread. When more than one market fits, you choose. Search shows no prices.';

/** As the API takes it: the responsible-gambling checks read all of it. */
const MAX_QUERY_LENGTH = 500;

/**
 * Market search (F13), behind the `market_search` flag. The app does no matching: it posts the phrase and shows
 * the API's answer. A resolved answer, or a choice that settles everything, opens the market's screen. A choice
 * that needs another step asks again with the same phrase and the choice's pins. Editing the phrase clears the
 * answer and its choices, so a choice is never applied to a different phrase.
 */
export function SearchScreen() {
  const flags = useFlags();
  const theme = useTheme();
  const router = useRouter();
  const [input, setInput] = useState('');
  const [asked, setAsked] = useState('');
  const [result, setResult] = useState<SearchResult | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const run = useRef(0);

  if (flags.status === 'loading') {
    return (
      <Screen>
        <SkeletonCards label="Checking what is available" count={1} />
      </Screen>
    );
  }
  if (!flags.isOn('market_search') || isFeatureDisabled(error)) {
    return (
      <Screen>
        <FeatureUnavailable />
      </Screen>
    );
  }

  async function search(q: string, refine?: SearchRefine) {
    const phrase = q.trim();
    if (!phrase || busy) return;
    const id = ++run.current;
    setBusy(true);
    setError(null);
    try {
      const answer = await searchMarkets({ q: phrase, ...refine });
      if (id !== run.current) return;
      const route = answer.status === 'resolved' && answer.target ? appRoute(answer.target.href) : null;
      setAsked(phrase);
      setResult(answer);
      if (route) router.push(route);
    } catch (caught) {
      if (id !== run.current) return;
      setResult(null);
      setError(caught);
    } finally {
      if (id === run.current) setBusy(false);
    }
  }

  function choose(choice: SearchChoice) {
    const route = choice.target ? appRoute(choice.target.href) : null;
    if (route) router.push(route);
    else search(asked, choice.refine);
  }

  return (
    <Screen>
      <Txt variant="secondary" tone="muted">
        {SEARCH_INTRO}
      </Txt>
      <View style={styles.composer}>
        <TextInput
          accessibilityLabel="Search markets"
          value={input}
          onChangeText={(text) => {
            setInput(text);
            if (result || error) {
              setResult(null);
              setError(null);
            }
          }}
          maxLength={MAX_QUERY_LENGTH}
          placeholder="A player or a team, and a market"
          placeholderTextColor={theme.muted}
          returnKeyType="search"
          autoCorrect={false}
          onSubmitEditing={() => search(input)}
          style={[styles.input, { color: theme.text, backgroundColor: theme.bg, borderColor: theme.borderStrong }]}
        />
        <Button label={busy ? 'Searching' : 'Search'} compact disabled={busy || !input.trim()} onPress={() => search(input)} />
      </View>
      {error ? <Notice tone="error" text={describeError(error, 'Search could not run. Try again.')} /> : null}
      {result ? <Answer result={result} onChoose={choose} onHelp={() => router.push('/settings')} /> : null}
    </Screen>
  );
}

function Answer({ result, onChoose, onHelp }: { result: SearchResult; onChoose: (choice: SearchChoice) => void; onHelp: () => void }) {
  const theme = useTheme();
  if (result.status === 'support') {
    const crisis = result.reason === 'crisis';
    return (
      <View style={[styles.card, { borderColor: theme.borderStrong, backgroundColor: theme.raised }]}>
        <Txt variant="heading" accessibilityRole="header">
          Help is available
        </Txt>
        <Txt style={styles.lines} selectable>
          {result.explanation}
        </Txt>
        <View style={styles.chips}>
          {crisis ? (
            <>
              <CrisisCall />
              <CrisisText />
              <EmergencyCall />
              <HelplineCall />
              <HelplineText />
            </>
          ) : (
            <>
              <HelplineCall />
              <HelplineText />
              <CrisisCall />
              <CrisisText />
            </>
          )}
        </View>
        <Button label="Responsible gambling" variant="ghost" compact onPress={onHelp} />
      </View>
    );
  }
  return (
    <View accessible={false} style={styles.answer}>
      <View accessible accessibilityLiveRegion="polite">
        <Txt style={styles.lines}>{result.explanation}</Txt>
      </View>
      {result.unrecognised.length ? (
        <View style={styles.block}>
          <Txt variant="secondary" weight="semibold">
            Not recognised
          </Txt>
          <Txt variant="secondary" tone="muted">
            {result.unrecognised.join(', ')}
          </Txt>
        </View>
      ) : null}
      {result.choices.map((choice, index) => (
        <Pressable
          key={index}
          accessibilityRole="button"
          accessibilityLabel={`${choice.label}, ${choice.detail}`}
          onPress={() => onChoose(choice)}
          style={({ pressed }) => [styles.choice, { borderColor: theme.border, backgroundColor: pressed ? theme.raised : theme.surface }]}>
          <Txt weight="semibold">{choice.label}</Txt>
          <Txt variant="secondary" tone="muted">
            {choice.detail}
          </Txt>
        </Pressable>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  composer: { flexDirection: 'row', alignItems: 'center', gap: space[2] },
  input: { flex: 1, minHeight: touchTarget, borderWidth: 1, borderRadius: radius.cell, paddingHorizontal: space[3], fontSize: fontSize.body },
  answer: { gap: space[3] },
  block: { gap: space[1] },
  lines: { lineHeight: 23 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: space[2] },
  card: { gap: space[3], padding: space[4], borderRadius: radius.panel, borderWidth: 1 },
  choice: { minHeight: touchTarget, justifyContent: 'center', gap: space[1], paddingHorizontal: space[4], paddingVertical: space[3], borderRadius: radius.panel, borderWidth: 1 },
});
