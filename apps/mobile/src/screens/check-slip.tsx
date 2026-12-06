import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { ApiError, apiRequest, createBet } from '@/api/client';
import type { BetCreate } from '@/api/types';
import { Field } from '@/components/form';
import { Price } from '@/components/price';
import { Screen } from '@/components/screen';
import { Button, FeatureUnavailable, Notice, Panel, PanelHeading } from '@/components/states';
import { Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { useFlag } from '@/providers/flags';
import { useSession } from '@/providers/session';
import { radius, space } from '@/theme';
import {
  answerSummary,
  booksUsedText,
  combinedBooksText,
  combinedReasonText,
  costText,
  draftReady,
  fairTime,
  ignoredLines,
  legTitle,
  MAX_SLIP_CHARS,
  missingForLog,
  placedAtFromText,
  slipRequest,
  type CheckedLeg,
  type SlipCheck,
} from '@/utils/check-slip';
import { formatLine, formatStart } from '@/utils/format';

export const CHECK_INTRO =
  "Paste a bet slip to see each leg's fair price, the best price available and what the offered price costs per $100. A leg OddVex cannot match with certainty is shown as cannot price, never guessed.";

/** Check My Bet (F01). Behind the `check_my_bet` flag; the placed-at field only while `snapshot_archive` is on. */
export function CheckSlipScreen() {
  const on = useFlag('check_my_bet');
  const archive = useFlag('snapshot_archive');
  const { user } = useSession();
  const [text, setText] = useState('');
  const [placed, setPlaced] = useState('');
  const [result, setResult] = useState<SlipCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [logged, setLogged] = useState<string | null>(null);

  if (!on) return <FeatureUnavailable />;

  async function check() {
    if (!text.trim()) return setError('Paste or type your slip first.');
    if (text.length > MAX_SLIP_CHARS) return setError(`A slip may have at most ${MAX_SLIP_CHARS} characters.`);
    const placedAt = archive ? placedAtFromText(placed) : null;
    if (placedAt === 'invalid') return setError('Write the time as 2026-03-14 19:05, or leave it empty.');
    setBusy(true);
    setError(null);
    setLogged(null);
    try {
      setResult(await apiRequest<SlipCheck>('/v1/check-my-bet', { auth: 'required', body: slipRequest(text, placedAt) }));
    } catch (caught) {
      setResult(null);
      setError(caught instanceof ApiError ? caught.message : 'The slip could not be checked.');
    } finally {
      setBusy(false);
    }
  }

  async function logBet() {
    if (!result || !draftReady(result)) return;
    setBusy(true);
    try {
      await createBet(result.log_draft as unknown as BetCreate);
      setLogged('The bet is in your tracker.');
    } catch (caught) {
      setLogged(caught instanceof ApiError ? caught.message : 'The bet could not be logged.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen>
      <Txt variant="secondary" tone="muted">
        {CHECK_INTRO}
      </Txt>
      {!user ? (
        <Notice tone="warn" text="Log in to check a slip." />
      ) : (
        <Panel>
          <View style={styles.block}>
            <Field
              label="Slip"
              hint="One leg per line. You can add the stake and the sportsbook, as on the slip."
              value={text}
              onChangeText={setText}
              multiline
              style={styles.slip}
              maxLength={MAX_SLIP_CHARS}
            />
            {archive ? (
              <Field
                label="When did you place it?"
                hint="Optional, in your local time, as 2026-03-14 19:05. With a time, prices come from the snapshot archive as of then."
                value={placed}
                onChangeText={setPlaced}
              />
            ) : null}
            <Button label="Check slip" onPress={check} disabled={busy} />
            {error ? <Notice tone="error" text={error} /> : null}
          </View>
        </Panel>
      )}
      {result ? <SlipAnswer result={result} onLog={logBet} logged={logged} busy={busy} /> : null}
    </Screen>
  );
}

function SlipAnswer({ result, onLog, logged, busy }: { result: SlipCheck; onLog: () => void; logged: string | null; busy: boolean }) {
  const missing = missingForLog(result);
  const ignored = ignoredLines(result);
  const combinedBooks = combinedBooksText(result);
  return (
    <View style={styles.block} accessibilityLiveRegion="polite">
      <PanelHeading title="Check" description={answerSummary(result)} />
      {result.legs.map((leg) => (
        <LegCard key={leg.position} leg={leg} />
      ))}
      {ignored.length ? (
        <View accessibilityLabel="Lines not read as legs">
          <Txt variant="secondary" weight="semibold" tone="muted">
            Lines not read as legs
          </Txt>
          {ignored.map((line, index) => (
            <Txt key={index} variant="caption" tone="muted">{`\u2022 ${line}`}</Txt>
          ))}
        </View>
      ) : null}
      {result.combined ? (
        <Panel>
          <View style={styles.block}>
            <Txt weight="semibold">Combined</Txt>
            {result.combined.status === 'priced' && result.combined.fair ? (
              <>
                <Row label="Fair price">
                  <Price price={result.combined.fair.price} />
                </Row>
                {combinedBooks ? (
                  <Txt variant="caption" tone="muted">{`${combinedBooks}, as of ${formatStart(result.combined.fair.as_of)}`}</Txt>
                ) : null}
                {result.combined.offered ? (
                  <Row label="Offered">
                    <Price price={result.combined.offered} />
                  </Row>
                ) : null}
                {costText(result.combined.cost_per_100) ? (
                  <Txt variant="caption" tone="muted">
                    {costText(result.combined.cost_per_100)}
                  </Txt>
                ) : null}
              </>
            ) : (
              <Txt variant="secondary" tone="muted">
                {combinedReasonText(result) ?? ''}
              </Txt>
            )}
          </View>
        </Panel>
      ) : null}
      <Txt variant="caption" tone="muted">
        {result.caveat}
      </Txt>
      {draftReady(result) ? (
        <>
          <Button label="Log to tracker" variant="secondary" onPress={onLog} disabled={busy} />
          {logged ? (
            <Txt variant="caption" tone="muted">
              {logged}
            </Txt>
          ) : null}
        </>
      ) : missing.length ? (
        <Txt variant="caption" tone="muted">{`To log this bet to your tracker, the slip needs ${missing.join(', ')}.`}</Txt>
      ) : null}
    </View>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <View style={styles.row}>
      <Txt variant="secondary" tone="muted">
        {label}
      </Txt>
      <View style={styles.rowValue}>{children}</View>
    </View>
  );
}

function LegCard({ leg }: { leg: CheckedLeg }) {
  const theme = useTheme();
  const books = booksUsedText(leg);
  return (
    <View style={[styles.card, { borderColor: theme.border, backgroundColor: theme.surface }]}>
      <Txt weight="semibold">{legTitle(leg)}</Txt>
      {leg.match ? (
        <Txt variant="caption" tone="muted">
          {leg.match.event_label}
        </Txt>
      ) : null}
      <Txt variant="caption" tone={leg.status === 'priced' ? 'accent' : 'warn'}>
        {leg.status === 'priced' ? 'Priced' : 'Cannot price'}
      </Txt>
      {leg.status === 'priced' && leg.fair ? (
        <>
          <Row label="Fair price">
            <Price price={leg.fair.price} />
          </Row>
          {books ? (
            <Txt variant="caption" tone="muted">{`${books}, as of ${formatStart(fairTime(leg))}`}</Txt>
          ) : null}
          {leg.offered ? (
            <Row label="Your price">
              <Price price={leg.offered} />
            </Row>
          ) : null}
          {leg.best_overall ? (
            <Row label={`Best price, ${leg.best_overall.sportsbook.name}`}>
              <Price price={leg.best_overall.price} />
              {leg.best_overall.line !== null && leg.best_overall.line !== undefined ? <Txt tone="muted">{` ${formatLine(leg.best_overall.line)}`}</Txt> : null}
            </Row>
          ) : null}
          {leg.best_at_your_books ? (
            <Row label={`Best at your books, ${leg.best_at_your_books.sportsbook.name}`}>
              <Price price={leg.best_at_your_books.price} />
            </Row>
          ) : null}
          {costText(leg.cost_per_100) ? (
            <Txt variant="caption" tone="muted">
              {costText(leg.cost_per_100)}
            </Txt>
          ) : null}
        </>
      ) : (
        <Txt variant="secondary" tone="muted">
          {leg.reason_text ?? ''}
        </Txt>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  slip: { minHeight: 140, textAlignVertical: 'top' },
  card: { gap: space[1], padding: space[3], borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.panel },
  row: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: space[2] },
  rowValue: { flexDirection: 'row', alignItems: 'center' },
});
