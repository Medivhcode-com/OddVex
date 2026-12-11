/**
 * Tap to Explain (F07). Every number on the odds, value, prop and tracker screens and the calculators is an
 * `Explainable`: activating it opens the API's explanation of that exact figure (method, version, two plain lines,
 * formula, recorded inputs, data time, source books) in a `Modal`. The modal renders the API's answer and the text
 * the screen shows; it does no arithmetic.
 *
 * - Market screens: without provenance in hand, activating a number turns explanation mode on (`request`). The
 *   screen adds `:explain` to its resource keys (which reloads) and `provenance: true` to its fetchers, wraps each
 *   carrier in an `ExplainScope` with its provenance, shows the `ExplainBanner` and pauses live refresh; the number
 *   with the requested id then opens.
 * - The tracker: the server rebuilds the figure (`POST /v1/bets/explain`); no reload.
 * - Calculators: the first tap sends the same request again with `provenance=true`.
 */
import { createContext, use, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Modal, Pressable, ScrollView, StyleSheet, View } from 'react-native';

import {
  bannerText,
  EXPLAIN_HINT,
  explainErrorMessage,
  explainId,
  fetchExplanation,
  loadWhyRules,
  type Explanation,
  type ExplainSource,
  type WhyRule,
} from '@/api/explain';
import { Button, Stat } from '@/components/states';
import { Num, Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { useFlag } from '@/providers/flags';
import { fontSize, radius, space, touchTarget } from '@/theme';

export type ExplainState = {
  /** The `tap_to_explain` flag is on: figures are explainable. */
  enabled: boolean;
  /** Explanation mode is on: fetch with `provenance=true`, show the banner, pause live refresh. */
  explaining: boolean;
  /** The id of the figure to open once its provenance is in hand ("1" for none). */
  open: string | null;
  /** Turns explanation mode on and opens the figure with this id when it is on screen. */
  request: (id: string) => void;
  /** Reloads the screen in explanation mode. */
  refresh: () => void;
  /** Turns explanation mode off. */
  done: () => void;
};

const off: ExplainState = {
  enabled: false,
  explaining: false,
  open: null,
  request: () => {},
  refresh: () => {},
  done: () => {},
};
const RootContext = createContext<ExplainState>(off);

/** A market screen's explanation state. `revision` changes on each Refresh, for the screen's resource keys. */
export function useExplainState(): ExplainState & { revision: number } {
  const enabled = useFlag('tap_to_explain');
  const [open, setOpen] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const request = useCallback((id: string) => setOpen(id), []);
  const refresh = useCallback(() => {
    setOpen('1');
    setRevision((n) => n + 1);
  }, []);
  const done = useCallback(() => setOpen(null), []);
  return useMemo(
    () => ({
      enabled,
      explaining: enabled && open !== null,
      open: enabled ? open : null,
      request,
      refresh,
      done,
      revision,
    }),
    [enabled, open, request, refresh, done, revision],
  );
}

/** The explanation state of a screen whose figures explain without a reload (the tracker, the calculators). */
export function useExplainEnabled(): ExplainState {
  const enabled = useFlag('tap_to_explain');
  return useMemo(() => ({ ...off, enabled }), [enabled]);
}

export function ExplainRoot({ state, children }: { state: ExplainState; children: ReactNode }) {
  return <RootContext value={state}>{children}</RootContext>;
}

type Scope = { carrier: string; source: ExplainSource | null };
const ScopeContext = createContext<Scope | null>(null);

/**
 * The object holding the figures inside: its stable carrier id and where its explanations come from (its
 * provenance in explanation mode, a tracker source, a calculator request).
 */
export function ExplainScope({
  carrier,
  source,
  children,
}: {
  carrier: string;
  source: ExplainSource | null;
  children: ReactNode;
}) {
  const value = useMemo(() => ({ carrier, source }), [carrier, source]);
  return <ScopeContext value={value}>{children}</ScopeContext>;
}

/** Whether figures are explainable here (the flag is on). */
export function useExplainOn(): boolean {
  return use(RootContext).enabled;
}

/**
 * One figure. `shown` is the raw value the API sent for `path`; `text` is the figure as the screen writes it.
 * With the flag off it renders exactly its children.
 */
type ExplainableProps = {
  path: string;
  shown: unknown;
  label: string;
  text: string;
  children: ReactNode;
  /** Tells apart a second display of the same figure on screen (`:note`), so every id on a screen is unique. */
  idSuffix?: string;
};

export function Explainable(props: ExplainableProps) {
  const root = use(RootContext);
  const scope = use(ScopeContext);
  // With the flag off (or outside a scope) nothing but the children renders: no state, no extra view.
  if (!root.enabled || !scope) return <>{props.children}</>;
  return <ExplainableOn {...props} root={root} scope={scope} />;
}

function ExplainableOn({
  path,
  shown,
  label,
  text,
  children,
  idSuffix = '',
  root,
  scope,
}: ExplainableProps & { root: ExplainState; scope: Scope }) {
  // null until the reader opens or closes the modal: then the requested id decides.
  const [choice, setChoice] = useState<boolean | null>(null);
  const id = explainId(scope.carrier, path) + idSuffix;
  const source = scope.source;
  const opened = source !== null && (choice ?? root.open === id);
  return (
    <>
      <Pressable
        testID={`explain:${id}`}
        accessibilityRole="button"
        accessibilityLabel={`${label}: ${text}`}
        accessibilityHint={EXPLAIN_HINT}
        hitSlop={8}
        onPress={() => (source ? setChoice(true) : root.request(id))}
        style={({ pressed }) => [styles.explainable, pressed && styles.pressed]}>
        {children}
      </Pressable>
      {opened && source ? (
        <ExplainModal
          source={source}
          path={path}
          shown={shown}
          label={label}
          text={text}
          onClose={() => setChoice(false)}
        />
      ) : null}
    </>
  );
}

/** A number that is not a calculation (a count, an id, an echo of the request, a form field), with its reason. */
export function ExplainExempt({
  reason,
  item,
  children,
}: {
  /** `null`: not exempt, the children as they are. */
  reason: 'count' | 'identifier' | 'echo' | 'input' | 'outside' | 'time' | null;
  /** For `outside` only: the backlog item that will put this figure under a record. */
  item?: string;
  children: ReactNode;
}) {
  // With explanations off the screen renders exactly as before: no extra view.
  const on = useExplainOn();
  if (!on || reason === null) return <>{children}</>;
  return <View testID={`explain-exempt:${reason}${item ? `:${item}` : ''}`}>{children}</View>;
}

/** Shown while explanation mode is on: the data time, Refresh and Done. */
export function ExplainBanner({ asOf }: { asOf?: string | null }) {
  const root = use(RootContext);
  const theme = useTheme();
  if (!root.explaining) return null;
  return (
    <View
      accessibilityRole="summary"
      style={[styles.banner, { borderColor: theme.border, backgroundColor: theme.surface }]}>
      <ExplainExempt reason="time">
        <Txt variant="secondary">{bannerText(asOf)}</Txt>
      </ExplainExempt>
      <View style={styles.bannerButtons}>
        <Button label="Refresh" variant="secondary" compact onPress={root.refresh} />
        <Button label="Done" variant="ghost" compact onPress={root.done} />
      </View>
    </View>
  );
}

type Loaded = { status: 'loading' } | { status: 'ready'; answer: Explanation } | { status: 'error'; message: string };

function ExplainModal({
  source,
  path,
  shown,
  label,
  text,
  onClose,
}: {
  source: ExplainSource;
  path: string;
  shown: unknown;
  label: string;
  text: string;
  onClose: () => void;
}) {
  const theme = useTheme();
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' });
  // The request is fixed when the modal opens: a re-render of the screen (a ticking clock) does not ask again.
  const [request] = useState(() => ({ source, path, shown }));
  useEffect(() => {
    let active = true;
    fetchExplanation(request.source, request.path, request.shown).then(
      (answer) => {
        if (active) setLoaded({ status: 'ready', answer });
      },
      (error: unknown) => {
        if (active) setLoaded({ status: 'error', message: explainErrorMessage(error) });
      },
    );
    return () => {
      active = false;
    };
  }, [request]);

  return (
    <Modal visible animationType="slide" presentationStyle="pageSheet" onRequestClose={onClose}>
      <View style={[styles.sheet, { backgroundColor: theme.bg }]}>
        <View style={styles.sheetHead}>
          <View style={styles.flex}>
            <Txt variant="heading" accessibilityRole="header">
              {label}
            </Txt>
            {loaded.status === 'ready' ? (
              <Txt variant="secondary" tone="muted">
                {loaded.answer.name}
              </Txt>
            ) : null}
          </View>
          <Button label="Close" variant="ghost" compact onPress={onClose} />
        </View>
        <ScrollView contentContainerStyle={styles.sheetBody}>
          {loaded.status === 'loading' ? (
            <Txt tone="muted" accessibilityLiveRegion="polite">
              Loading the explanation…
            </Txt>
          ) : loaded.status === 'error' ? (
            <Txt tone="error" accessibilityRole="alert">
              {loaded.message}
            </Txt>
          ) : (
            <ExplanationBody answer={loaded.answer} text={text} />
          )}
        </ScrollView>
      </View>
    </Modal>
  );
}

function Rows({ rows }: { rows: { label: string; value: string }[] }) {
  return (
    <View style={styles.rows}>
      {rows.map((row, index) => (
        <View key={`${row.label}-${index}`} style={styles.row}>
          <Txt variant="secondary" tone="muted" style={styles.rowLabel}>
            {row.label}
          </Txt>
          <Num size={fontSize.secondary} style={styles.flex}>
            {row.value}
          </Num>
        </View>
      ))}
    </View>
  );
}

/** The API's explanation, rendered as received. */
export function ExplanationBody({ answer, text }: { answer: Explanation; text: string }) {
  return (
    <View style={styles.body}>
      {answer.value_text !== null ? (
        <View>
          <Txt variant="secondary" tone="muted">
            Exact value
          </Txt>
          <Num>{answer.value_text}</Num>
          {text && text !== answer.value_text ? (
            <Txt variant="secondary" tone="muted">
              Shown as {text}
            </Txt>
          ) : null}
        </View>
      ) : null}
      <View style={styles.lines}>
        {answer.summary.map((line) => (
          <Txt key={line}>{line}</Txt>
        ))}
      </View>
      {answer.formula ? (
        <Txt>
          <Txt tone="muted">Formula </Txt>
          {answer.formula}
        </Txt>
      ) : null}
      {answer.steps.length ? (
        <View style={styles.lines}>
          <Txt weight="semibold">Earlier steps</Txt>
          {answer.steps.map((step) => (
            <View key={`${step.method}-${step.output}`}>
              <Txt>
                {step.name} ({step.method}, version {step.version})
              </Txt>
              <Txt variant="secondary" tone="muted">
                {step.formula}
              </Txt>
            </View>
          ))}
        </View>
      ) : null}
      {answer.arguments.length ? <Rows rows={answer.arguments} /> : null}
      {answer.inputs.map((input) => (
        <View key={input.name} style={styles.lines}>
          <Txt weight="semibold">{input.label}</Txt>
          <Rows rows={input.rows} />
          {input.more ? (
            <Txt variant="secondary" tone="muted">
              And {input.more} more.
            </Txt>
          ) : null}
          {input.name === 'facts' ? (
            <Txt variant="secondary" tone="muted">
              The full list is your settled bets in the tracker.
            </Txt>
          ) : null}
        </View>
      ))}
      {answer.subjects.length ? (
        <Rows
          rows={answer.subjects.map((subject) => ({
            label: subject.path,
            value: String(subject.value),
          }))}
        />
      ) : null}
      <Rows
        rows={[
          { label: 'Data as of', value: answer.as_of },
          ...(answer.stored_at ? [{ label: 'Stored', value: answer.stored_at }] : []),
          ...(answer.source_books.length
            ? [
                {
                  label: 'Data from',
                  value: answer.source_books.map((book) => book.name ?? book.key).join(', '),
                },
              ]
            : []),
          ...(answer.method
            ? [
                {
                  label: 'Method',
                  value: `${answer.method}, version ${answer.version}`,
                },
              ]
            : []),
        ]}
      />
      {answer.data_mode === 'synthetic' ? (
        <Txt variant="caption" tone="accent">
          Synthetic data
        </Txt>
      ) : null}
    </View>
  );
}

export type StatFigure = { path: string; shown: unknown; text: string; label: string };

/** Text with explainable figures in it ("6 of 10 games"): plain strings carry their own spacing. */
export type FigureParts = readonly (string | StatFigure)[];

/** The plain text of `parts`, as the screen writes it with explanations off. */
export function partsText(parts: FigureParts): string {
  return parts.map((part) => (typeof part === 'string' ? part : part.text)).join('');
}

/** `parts` in a row: each figure explainable, each string as it is. */
export function FigureLine({ parts }: { parts: FigureParts }) {
  return (
    <View style={styles.inline}>
      {parts.map((part, index) =>
        typeof part === 'string' ? (
          part.trim() ? (
            <Txt key={index} variant="caption" tone="muted">
              {part.trim()}
            </Txt>
          ) : null
        ) : (
          <Explainable key={index} path={part.path} shown={part.shown} label={part.label} text={part.text}>
            <Txt variant="caption" tone="muted">
              {part.text}
            </Txt>
          </Explainable>
        ),
      )}
    </View>
  );
}

/**
 * A `Stat` whose figures are explainable: `figures` joined by `separator` ("12-8-1" is three figures), and an
 * optional hint figure followed by plain words ("$120.00" + "staked"), or a hint made of `hintParts`. With the flag
 * off it is the plain `Stat`.
 */
export function ExplainStat({
  label,
  figures,
  separator = '-',
  hint,
  hintParts,
  tone,
  emptyValue,
  labelIsEcho = false,
  hintIsEcho = false,
}: {
  label: string;
  figures: readonly StatFigure[];
  separator?: string;
  hint?: { before?: string; figure?: StatFigure; words: string };
  hintParts?: FigureParts;
  tone?: 'accent' | 'error';
  /** The value written when there is no figure ("n/a"). */
  emptyValue?: string;
  /** A label holding a digit that names how the figure is defined ("95% range"): marked as an echo. */
  labelIsEcho?: boolean;
  /** Hint words holding a digit that defines the figure ("Bets with a value above 0"): marked as an echo. */
  hintIsEcho?: boolean;
}) {
  const on = useExplainOn();
  const value = figures.length ? figures.map((figure) => figure.text).join(separator) : (emptyValue ?? '');
  const hintText = hintParts
    ? partsText(hintParts)
    : hint
      ? [hint.before, hint.figure?.text, hint.words].filter(Boolean).join(' ')
      : undefined;
  if (!on) return <Stat label={label} value={value} hint={hintText} tone={tone} />;
  const labelText = (
    <Txt variant="caption" tone="muted">
      {label}
    </Txt>
  );
  return (
    <View style={styles.stat}>
      {labelIsEcho ? <ExplainExempt reason="echo">{labelText}</ExplainExempt> : labelText}
      <View style={styles.inline}>
        {figures.length === 0 ? (
          <Num size={fontSize.score} tone={tone ?? 'text'} weight="semibold">
            {emptyValue ?? ''}
          </Num>
        ) : null}
        {figures.map((figure, index) => (
          <View key={figure.path} style={styles.inline}>
            {index > 0 ? (
              <Num size={fontSize.score} tone={tone ?? 'text'} weight="semibold">
                {separator}
              </Num>
            ) : null}
            <Explainable path={figure.path} shown={figure.shown} label={figure.label} text={figure.text}>
              <Num size={fontSize.score} tone={tone ?? 'text'} weight="semibold">
                {figure.text}
              </Num>
            </Explainable>
          </View>
        ))}
      </View>
      {hintParts ? <FigureLine parts={hintParts} /> : null}
      {hint && !hintParts ? (
        <ExplainExempt reason={hintIsEcho ? 'echo' : null}>
        <View style={styles.inline}>
          {hint.before ? (
            <Txt variant="caption" tone="muted">
              {hint.before}
            </Txt>
          ) : null}
          {hint.figure ? (
            <Explainable path={hint.figure.path} shown={hint.figure.shown} label={hint.figure.label} text={hint.figure.text}>
              <Txt variant="caption" tone="muted">
                {hint.figure.text}
              </Txt>
            </Explainable>
          ) : null}
          <Txt variant="caption" tone="muted">
            {hint.words}
          </Txt>
        </View>
        </ExplainExempt>
      ) : null}
    </View>
  );
}

/** "Why is this here?": the reviewed rule that put a card or an alert on screen (`value.row`, `notification.<kind>`). */
export function WhyLink({ ruleKey }: { ruleKey: string }) {
  const enabled = useFlag('tap_to_explain');
  const [open, setOpen] = useState(false);
  const [rule, setRule] = useState<WhyRule | null | undefined>(undefined);
  if (!enabled) return null;
  return (
    <View>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        hitSlop={8}
        style={styles.why}
        onPress={() => {
          setOpen((value) => !value);
          if (rule === undefined) loadWhyRules().then((found) => setRule(found.get(ruleKey) ?? null));
        }}>
        <Txt variant="caption" tone="muted" style={styles.underline}>
          Why is this here?
        </Txt>
      </Pressable>
      {open ? (
        rule === undefined ? (
          <Txt variant="caption" tone="muted">
            Loading…
          </Txt>
        ) : rule === null ? null : (
          <View style={styles.lines}>
            <Txt variant="caption" weight="semibold">
              {rule.title}
            </Txt>
            {rule.summary.map((line) => (
              <Txt key={line} variant="caption">
                {line}
              </Txt>
            ))}
          </View>
        )
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  explainable: {
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderStyle: 'dotted',
    alignSelf: 'flex-start',
  },
  pressed: { opacity: 0.6 },
  banner: {
    borderWidth: StyleSheet.hairlineWidth,
    borderRadius: radius.cell,
    padding: space[3],
    gap: space[2],
  },
  bannerButtons: { flexDirection: 'row', gap: space[2] },
  sheet: { flex: 1 },
  sheetHead: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: space[3],
    padding: space[4],
  },
  sheetBody: { padding: space[4], paddingTop: 0, paddingBottom: space[8] },
  flex: { flex: 1 },
  body: { gap: space[4] },
  lines: { gap: space[1] },
  rows: { gap: space[1] },
  row: { flexDirection: 'row', gap: space[3] },
  rowLabel: { width: 128 },
  why: {
    minHeight: touchTarget,
    justifyContent: 'center',
    alignSelf: 'flex-start',
  },
  underline: { textDecorationLine: 'underline' },
  stat: { width: '47%', flexGrow: 1, gap: 2 },
  inline: { flexDirection: 'row', alignItems: 'baseline', flexWrap: 'wrap', columnGap: space[1] },
});
