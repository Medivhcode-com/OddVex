/**
 * Bet tags (F15) on a bet card: the bet's tags as chips and a "Tags" sheet of switches with Save
 * (`PUT /v1/bets/{id}/tags`). Shown only while the `bet_tags` flag is on (the tracker passes the account's tags
 * only then). The server decides what is allowed (at most 5 per bet) and its message is shown as it is.
 */
import { useRouter } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { describeError, setBetTags } from '@/api/client';
import type { Bet, BetTag } from '@/api/types';
import { ExplainExempt } from '@/components/explain';
import { SwitchRow } from '@/components/form';
import { Button } from '@/components/states';
import { Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { radius, space } from '@/theme';
import { tagNames } from '@/utils/bet-tags';

export function BetTags({ bet, tags, title, onChanged }: { bet: Bet; tags: readonly BetTag[]; title: string; onChanged: () => void }) {
  const theme = useTheme();
  const router = useRouter();
  const chosen = bet.tag_ids ?? [];
  const names = tagNames(chosen, tags);
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<string[]>(chosen);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await setBetTags(bet.id, picked);
      setOpen(false);
      onChanged();
    } catch (caught) {
      setError(describeError(caught, "That didn't work. Try again."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.block}>
      {names.length ? (
        // The user's own labels, which may hold digits: not a calculation.
        <ExplainExempt reason="identifier">
          <View style={styles.chips} accessible accessibilityLabel={`Tags: ${names.join(', ')}`}>
            {names.map((name) => (
              <View key={name} style={[styles.chip, { borderColor: theme.border, backgroundColor: theme.raised }]}>
                <Txt variant="caption">{name}</Txt>
              </View>
            ))}
          </View>
        </ExplainExempt>
      ) : null}
      {open ? (
        <View style={[styles.sheet, { borderColor: theme.border }]}>
          <Txt variant="heading" accessibilityRole="header">
            Tags for this bet
          </Txt>
          {tags.length === 0 ? (
            <>
              <Txt variant="secondary" tone="muted">
                No tags yet.
              </Txt>
              <Button label="Create a tag" variant="secondary" compact onPress={() => router.push('/tags')} />
            </>
          ) : (
            tags.map((tag) => (
              <ExplainExempt key={tag.id} reason="identifier">
                <SwitchRow
                  label={tag.name}
                  value={picked.includes(tag.id)}
                  onChange={(on) => setPicked((now) => (on ? [...now, tag.id] : now.filter((one) => one !== tag.id)))}
                />
              </ExplainExempt>
            ))
          )}
          {error ? (
            <Txt variant="secondary" tone="error" accessibilityRole="alert" accessibilityLiveRegion="assertive">
              {error}
            </Txt>
          ) : null}
          <View style={styles.actions}>
            <Button label="Save tags" compact disabled={busy || tags.length === 0} onPress={save} />
            <Button label="Cancel" variant="ghost" compact onPress={() => setOpen(false)} />
          </View>
        </View>
      ) : (
        <View style={styles.actions}>
          <Button
            label="Tags"
            variant="ghost"
            compact
            accessibilityLabel={`Tags for ${title}`}
            onPress={() => {
              setPicked(chosen);
              setError(null);
              setOpen(true);
            }}
          />
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[2] },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: space[2] },
  chip: { borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.pill, paddingHorizontal: space[3], paddingVertical: space[1] },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: space[2] },
  sheet: { gap: space[3], borderTopWidth: StyleSheet.hairlineWidth, paddingTop: space[3] },
});
