import { useState, type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { describeError, quantClv, quantConvert, quantEv, quantNoVig } from '@/api/client';
import type { ClvResult, ConvertResult, EntryOddsFormat, EvResult, NoVigResult } from '@/api/types';
import { DollarAmounts } from '@/components/dollar-amounts';
import { ExplainScope, ExplainStat, Explainable, useExplainEnabled, ExplainRoot } from '@/components/explain';
import { Choice, Field } from '@/components/form';
import { Button, Notice, Panel, PanelHeading, StatGrid, Working } from '@/components/states';
import { Num, Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { fontSize, space } from '@/theme';
import { dollarLines, dollarSentence } from '@/utils/dollars';
import { cleanOdds, formatAmerican, formatMoney, formatPercent, formatSignedPercent } from '@/utils/format';

const FORMATS: readonly { value: EntryOddsFormat; label: string }[] = [
  { value: 'american', label: 'American' },
  { value: 'decimal', label: 'Decimal' },
  { value: 'fractional', label: 'Fractional' },
];

/**
 * Runs one calculation on the API and holds its result or error. The app never works a number out itself:
 * what is typed goes to `/v1/quant/*` and what comes back is displayed.
 */
function useCalc<Body, Result>(request: (body: Body) => Promise<Result>) {
  const [result, setResult] = useState<Result | null>(null);
  // The request behind `result`: an explanation sends it again with `provenance=true` (F07).
  const [sent, setSent] = useState<Body | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function run(body: Body) {
    setBusy(true);
    setError(null);
    try {
      setResult(await request(body));
      setSent(body);
    } catch (caught) {
      setResult(null);
      setSent(null);
      setError(describeError(caught, 'The calculation failed. Check the values and try again.'));
    } finally {
      setBusy(false);
    }
  }
  return { result, sent, error, busy, run };
}

/** The figures of one calculator answer, explained from the request that produced it. */
function CalcScope({ endpoint, sent, children }: { endpoint: string; sent: unknown; children: ReactNode }) {
  const explain = useExplainEnabled();
  return (
    <ExplainRoot state={explain}>
      <ExplainScope carrier={`calc:${endpoint.split('/').pop()}`} source={sent === null ? null : { kind: 'calc', endpoint, body: sent }}>
        {children}
      </ExplainScope>
    </ExplainRoot>
  );
}

type F = { path: string; shown: unknown; text: string; label: string };
const fig = (path: string, shown: unknown, text: string, label: string): F => ({ path, shown, text, label });

function Calc({ title, description, error, children }: { title: string; description: string; error: string | null; children: ReactNode }) {
  return (
    <Panel>
      <View style={styles.calc}>
        <PanelHeading title={title} description={description} />
        {children}
        {error ? <Notice tone="error" text={error} /> : null}
      </View>
    </Panel>
  );
}

function OddsFormatChoice({ name, value, onChange }: { name: string; value: EntryOddsFormat; onChange: (format: EntryOddsFormat) => void }) {
  return <Choice label={`${name} odds format`} options={FORMATS} value={value} onChange={onChange} />;
}

function Results({ label, children }: { label: string; children: ReactNode }) {
  return (
    <View accessibilityLabel={label} accessibilityLiveRegion="polite" style={styles.results}>
      {children}
    </View>
  );
}

export function ConvertCalculator() {
  const [odds, setOdds] = useState('-110');
  const [format, setFormat] = useState<EntryOddsFormat>('american');
  const calc = useCalc<Parameters<typeof quantConvert>[0], ConvertResult>(quantConvert);
  const price = calc.result?.price;
  return (
    <Calc title="Odds converter" description="Turn a price into every format and the probability it implies." error={calc.error}>
      <Field label="Odds to convert" mono keyboardType="numbers-and-punctuation" value={odds} onChangeText={setOdds} />
      <OddsFormatChoice name="Converter" value={format} onChange={setFormat} />
      <Button label="Convert" disabled={calc.busy} onPress={() => calc.run({ odds: cleanOdds(odds), odds_format: format })} />
      {calc.result && price ? (
        <CalcScope endpoint="/v1/quant/convert" sent={calc.sent}>
        <Results label="Converted price">
          <StatGrid>
            <ExplainStat label="American" figures={[fig('price', price, formatAmerican(price.american), 'American odds')]} />
            <ExplainStat label="Decimal" figures={[fig('price', price, price.decimal.toFixed(3), 'Decimal odds')]} />
            <ExplainStat label="Fractional" figures={[fig('price', price, price.fractional, 'Fractional odds')]} />
            <ExplainStat label="Implied probability" figures={[fig('price', price, formatPercent(price.implied_probability, 2), 'Implied probability')]} />
          </StatGrid>
          <DollarAmounts dollars={calc.result.dollars} />
          <Working steps={calc.result.steps} />
        </Results>
        </CalcScope>
      ) : null}
    </Calc>
  );
}

export function NoVigCalculator() {
  const theme = useTheme();
  const [sides, setSides] = useState(['-110', '-110']);
  const [format, setFormat] = useState<EntryOddsFormat>('american');
  const calc = useCalc<Parameters<typeof quantNoVig>[0], NoVigResult>(quantNoVig);
  const explainOn = useExplainEnabled().enabled;
  return (
    <Calc title="No-vig calculator" description="Enter every side of one market to remove the sportsbook's margin." error={calc.error}>
      {sides.map((side, index) => (
        <Field
          key={index}
          label={`Side ${index + 1}`}
          mono
          keyboardType="numbers-and-punctuation"
          value={side}
          onChangeText={(text) => setSides((current) => current.map((value, i) => (i === index ? text : value)))}
        />
      ))}
      <OddsFormatChoice name="No-vig" value={format} onChange={setFormat} />
      <View style={styles.actions}>
        <Button label="Remove the vig" disabled={calc.busy} onPress={() => calc.run({ odds: sides.map(cleanOdds), odds_format: format })} />
        <Button
          label={sides.length === 2 ? 'Add a third side' : 'Use two sides'}
          variant="secondary"
          onPress={() => setSides((current) => (current.length === 2 ? [...current, ''] : current.slice(0, 2)))}
        />
      </View>
      {calc.result ? (
        <CalcScope endpoint="/v1/quant/no-vig" sent={calc.sent}>
        <Results label="No-vig result">
          {calc.result.outcomes.map((outcome, index) => (
            <View
              key={index}
              accessible={!explainOn}
              accessibilityLabel={[
                `${outcome.label}: price ${formatAmerican(outcome.price.american)}, implied ${formatPercent(outcome.implied_probability, 2)}, no-vig ${formatPercent(outcome.no_vig_probability, 2)}, fair price ${formatAmerican(outcome.fair_price.american)}`,
                dollarSentence(outcome.dollars, { basis: false }),
                dollarSentence(outcome.fair_price_dollars, { fairPrice: true, basis: false }),
              ]
                .filter(Boolean)
                .join('. ')}
              style={[styles.outcome, { borderTopColor: theme.border }]}>
              <View style={styles.outcomeHead}>
                <Txt weight="semibold">{outcome.label}</Txt>
                <Explainable
                  path={`outcomes[${index}].price`}
                  shown={outcome.price}
                  label={`${outcome.label} price`}
                  text={formatAmerican(outcome.price.american)}>
                  <Num>{formatAmerican(outcome.price.american)}</Num>
                </Explainable>
              </View>
              <View style={styles.triple}>
                <Mini
                  label="Implied"
                  figure={fig(`outcomes[${index}].implied_probability`, outcome.implied_probability, formatPercent(outcome.implied_probability, 2), `${outcome.label} implied`)}
                />
                <Mini
                  label="No-vig"
                  figure={fig(`outcomes[${index}].no_vig_probability`, outcome.no_vig_probability, formatPercent(outcome.no_vig_probability, 2), `${outcome.label} no-vig`)}
                  strong
                />
                <Mini
                  label="Fair price"
                  figure={fig(`outcomes[${index}].fair_price`, outcome.fair_price, formatAmerican(outcome.fair_price.american), `${outcome.label} fair price`)}
                />
              </View>
              <DollarAmounts dollars={outcome.dollars} showBasis={false} />
              <DollarAmounts dollars={outcome.fair_price_dollars} fairPrice showBasis={false} />
            </View>
          ))}
          {calc.result.outcomes[0]?.dollars ? (
            <Txt variant="caption" tone="muted">
              {dollarLines(calc.result.outcomes[0].dollars).basis}
            </Txt>
          ) : null}
          <StatGrid>
            <ExplainStat
              label="Overround"
              figures={[fig('overround', calc.result.overround, formatPercent(calc.result.overround, 2), 'Overround')]}
              hint={{ words: 'Implied probabilities minus 100%' }}
            />
            <ExplainStat
              label="Hold"
              figures={[fig('hold', calc.result.hold, formatPercent(calc.result.hold, 2), 'Hold')]}
              hint={{ words: "The book's theoretical margin" }}
            />
          </StatGrid>
          <Working steps={calc.result.steps} />
        </Results>
        </CalcScope>
      ) : null}
    </Calc>
  );
}

function Mini({ label, figure, strong = false }: { label: string; figure: F; strong?: boolean }) {
  return (
    <View style={styles.mini}>
      <Txt variant="caption" tone="muted">
        {label}
      </Txt>
      <Explainable path={figure.path} shown={figure.shown} label={figure.label} text={figure.text}>
        <Num size={fontSize.secondary} tone={strong ? 'text' : 'muted'} weight={strong ? 'semibold' : 'regular'}>
          {figure.text}
        </Num>
      </Explainable>
    </View>
  );
}

const signTone = (value: number) => (value > 0 ? 'accent' : value < 0 ? 'error' : undefined);

export function EvCalculator() {
  const [odds, setOdds] = useState('+150');
  const [format, setFormat] = useState<EntryOddsFormat>('american');
  const [probability, setProbability] = useState('45');
  const [stake, setStake] = useState('100');
  const [localError, setLocalError] = useState<string | null>(null);
  const calc = useCalc<Parameters<typeof quantEv>[0], EvResult>(quantEv);

  const submit = () => {
    const percent = Number(probability);
    if (!(percent > 0 && percent < 100)) return setLocalError('Enter a win probability between 0 and 100.');
    setLocalError(null);
    // The percentage typed becomes the fraction the API expects; that is a unit change, not betting math.
    return calc.run({ odds: cleanOdds(odds), odds_format: format, win_probability: percent / 100, stake: Number(stake) || 1 });
  };

  const result = localError ? null : calc.result;
  return (
    <Calc title="Expected value" description="What a bet is worth on average, if your win probability is right." error={localError ?? calc.error}>
      <Field label="Odds for expected value" mono keyboardType="numbers-and-punctuation" value={odds} onChangeText={setOdds} />
      <OddsFormatChoice name="Expected value" value={format} onChange={setFormat} />
      <Field label="Your win probability (%)" mono keyboardType="decimal-pad" value={probability} onChangeText={setProbability} />
      <Field label="Expected value stake ($)" mono keyboardType="decimal-pad" value={stake} onChangeText={setStake} />
      <Button label="Calculate expected value" disabled={calc.busy} onPress={submit} />
      {result ? (
        <CalcScope endpoint="/v1/quant/ev" sent={calc.sent}>
        <Results label="Expected value result">
          <StatGrid>
            <ExplainStat
              label="Expected value"
              figures={[fig('ev_per_unit', result.ev_per_unit, formatSignedPercent(result.ev_per_unit, 2), 'Expected value')]}
              tone={signTone(result.ev_per_unit)}
              hint={{ words: 'Per dollar staked' }}
            />
            <ExplainStat
              label="Expected profit"
              figures={[fig('expected_profit', result.expected_profit, formatMoney(result.expected_profit, { signed: true }), 'Expected profit')]}
              hint={{ before: 'On a', figure: fig('stake', result.stake, formatMoney(result.stake), 'Stake'), words: 'stake' }}
            />
            <ExplainStat
              label="Break-even"
              figures={[fig('breakeven_probability', result.breakeven_probability, formatPercent(result.breakeven_probability, 2), 'Break-even')]}
              hint={{ words: 'Win rate needed at this price' }}
            />
            <ExplainStat
              label="Edge"
              figures={[fig('edge', result.edge, formatSignedPercent(result.edge, 2), 'Edge')]}
              hint={{ words: 'Your probability minus break-even' }}
            />
          </StatGrid>
          <DollarAmounts dollars={result.dollars} />
          <Notice title="Only as good as the probability you entered" text={result.caveat} />
          <Working steps={result.steps} />
        </Results>
        </CalcScope>
      ) : null}
    </Calc>
  );
}

export function ClvCalculator() {
  const [odds, setOdds] = useState('+150');
  const [closing, setClosing] = useState('+135');
  const [opposite, setOpposite] = useState('');
  const [format, setFormat] = useState<EntryOddsFormat>('american');
  const calc = useCalc<Parameters<typeof quantClv>[0], ClvResult>(quantClv);
  const result = calc.result;
  return (
    <Calc title="Closing line value" description="Compare the price you took with where the market closed." error={calc.error}>
      <Field label="Price you took" mono keyboardType="numbers-and-punctuation" value={odds} onChangeText={setOdds} />
      <Field label="Closing price" mono keyboardType="numbers-and-punctuation" value={closing} onChangeText={setClosing} />
      <Field
        label="Closing price, other side"
        mono
        keyboardType="numbers-and-punctuation"
        placeholder="Optional"
        value={opposite}
        onChangeText={setOpposite}
      />
      <OddsFormatChoice name="Closing line value" value={format} onChange={setFormat} />
      <Button
        label="Calculate closing line value"
        disabled={calc.busy}
        onPress={() =>
          calc.run({
            odds: cleanOdds(odds),
            closing_odds: cleanOdds(closing),
            closing_opposite_odds: opposite.trim() ? cleanOdds(opposite) : null,
            odds_format: format,
          })
        }
      />
      {result ? (
        <CalcScope endpoint="/v1/quant/clv" sent={calc.sent}>
        <Results label="Closing line value result">
          <StatGrid>
            <ExplainStat
              label="Closing line value"
              figures={[fig('clv', result.clv, formatSignedPercent(result.clv, 2), 'Closing line value')]}
              tone={signTone(result.clv)}
              hint={{ words: result.beat_close ? 'You beat the close' : 'The close was as good or better' }}
            />
            <ExplainStat
              label="Closing no-vig probability"
              figures={[
                fig('closing_no_vig_probability', result.closing_no_vig_probability, formatPercent(result.closing_no_vig_probability, 2), 'Closing no-vig probability'),
              ]}
              hint={{ words: "Needs the other side's closing price" }}
            />
            <ExplainStat
              label="Probability gained"
              figures={[
                fig('no_vig_probability_delta', result.no_vig_probability_delta, formatSignedPercent(result.no_vig_probability_delta, 2), 'Probability gained'),
              ]}
              hint={{ words: 'Closing no-vig minus your break-even' }}
            />
          </StatGrid>
          {result.dollars ? (
            <View>
              <Txt variant="caption" tone="muted">
                Price you took
              </Txt>
              <DollarAmounts dollars={result.dollars} />
              <Txt variant="caption" tone="muted">
                Closing price
              </Txt>
              <DollarAmounts dollars={result.closing_price_dollars} />
            </View>
          ) : null}
          <Working steps={result.steps} />
        </Results>
        </CalcScope>
      ) : null}
    </Calc>
  );
}

const styles = StyleSheet.create({
  calc: { gap: space[3] },
  results: { gap: space[3], paddingTop: space[1] },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: space[3] },
  outcome: { gap: space[2], paddingTop: space[3], borderTopWidth: StyleSheet.hairlineWidth },
  outcomeHead: { flexDirection: 'row', alignItems: 'baseline', justifyContent: 'space-between', gap: space[3] },
  triple: { flexDirection: 'row', gap: space[4] },
  mini: { gap: 2 },
});
