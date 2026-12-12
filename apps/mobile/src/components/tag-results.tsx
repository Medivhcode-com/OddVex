/**
 * Results by tag (F15): one panel, on the analytics screen or (when `tracker_analytics` is off) on the tags screen,
 * never both. Rows come in the API's order (tag name); there is no sort and no "best tag". Every figure is the
 * API's, explainable from the account (`source: tag_results`); counts are marked as counts. ROI is shown over its
 * own count (`counted`) and average CLV over its own sample (`clv_sample`).
 */
import { StyleSheet, View } from 'react-native';

import type { ExplainSource } from '@/api/explain';
import type { TagResultRow, TagResults as Results } from '@/api/types';
import { Explainable, ExplainExempt, ExplainScope } from '@/components/explain';
import { Notice, Panel, PanelHeading } from '@/components/states';
import { Num, Txt } from '@/components/text';
import { useTheme } from '@/hooks/use-theme';
import { space } from '@/theme';
import { clvCount, clvMissing, NO_SPREAD, notEnoughData, RESULTS_FAILED, roiCount, unpricedText } from '@/utils/bet-tags';
import { formatSignedPercent, formatStart } from '@/utils/format';

// One object for the screen's life, so the scope's value does not change on every render.
const SOURCE: ExplainSource = { kind: 'tag_results' };

function Figure({ path, shown, label, text }: { path: string; shown: unknown; label: string; text: string }) {
  return (
    <Explainable path={path} shown={shown} label={label} text={text}>
      <Num weight="semibold">{text}</Num>
    </Explainable>
  );
}

function Count({ text }: { text: string }) {
  return (
    <ExplainExempt reason="count">
      <Txt variant="caption" tone="muted">
        {text}
      </Txt>
    </ExplainExempt>
  );
}

function Cell({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <View style={styles.cell}>
      <Txt variant="caption" tone="muted">
        {label}
      </Txt>
      {children}
    </View>
  );
}

function Row({ row, at, min }: { row: TagResultRow; at: string; min: number }) {
  const theme = useTheme();
  const roiShown = row.status === 'ok' && row.roi !== null && row.roi !== undefined;
  const rangeShown =
    row.status === 'ok' && row.interval_status !== 'no_spread' && row.roi_low !== null && row.roi_low !== undefined && row.roi_high !== null && row.roi_high !== undefined;
  const clvShown = row.clv_status === 'ok' && row.avg_clv !== null && row.avg_clv !== undefined;
  return (
    <View testID="tag-result-row" style={[styles.row, { borderTopColor: theme.border }]}>
      <ExplainExempt reason="identifier">
        <Txt weight="semibold">{row.name}</Txt>
      </ExplainExempt>
      {row.unpriced > 0 ? <Count text={unpricedText(row.unpriced)} /> : null}
      <View style={styles.cells}>
        <Cell label="ROI">
          {roiShown ? (
            <>
              <Figure path={`${at}.roi`} shown={row.roi} label={`${row.name} ROI`} text={formatSignedPercent(row.roi)} />
              <Count text={roiCount(row.counted)} />
            </>
          ) : (
            <Count text={notEnoughData(row, min)} />
          )}
        </Cell>
        <Cell label="95% range">
          {row.status !== 'ok' ? (
            <Txt variant="secondary" tone="muted">
              Not shown
            </Txt>
          ) : rangeShown ? (
            <View style={styles.inline}>
              <Figure path={`${at}.roi_low`} shown={row.roi_low} label={`${row.name} range, low`} text={formatSignedPercent(row.roi_low)} />
              <Txt variant="secondary" tone="muted">
                to
              </Txt>
              <Figure path={`${at}.roi_high`} shown={row.roi_high} label={`${row.name} range, high`} text={formatSignedPercent(row.roi_high)} />
            </View>
          ) : (
            <Txt variant="secondary" tone="muted">
              {NO_SPREAD}
            </Txt>
          )}
        </Cell>
        <Cell label="Average CLV">
          {clvShown ? (
            <>
              <Figure path={`${at}.avg_clv`} shown={row.avg_clv} label={`${row.name} average CLV`} text={formatSignedPercent(row.avg_clv)} />
              <Count text={clvCount(row.clv_sample)} />
            </>
          ) : (
            <Count text={clvMissing(row.clv_sample)} />
          )}
        </Cell>
      </View>
    </View>
  );
}

/** In place of the panel when the results could not be read: the rest of the screen stays as it is. */
export function TagResultsFailed() {
  return <Notice text={RESULTS_FAILED} />;
}

export function TagResults({ results }: { results: Results }) {
  return (
    <ExplainScope carrier="tag_results" source={SOURCE}>
      <Panel>
        <View style={styles.block}>
          <PanelHeading title="Results by tag" description="In tag name order." />
          <ExplainExempt reason="time">
            <Txt variant="caption" tone="muted">
              {`As of ${formatStart(results.as_of)}`}
            </Txt>
          </ExplainExempt>
          {results.tags.length === 0 ? (
            <Txt variant="secondary" tone="muted">
              No tags yet.
            </Txt>
          ) : (
            results.tags.map((row, index) => <Row key={row.tag_id} row={row} at={`tags[${index}]`} min={results.min_settled_bets} />)
          )}
          <Txt variant="caption" tone="muted">
            {results.note}
          </Txt>
        </View>
      </Panel>
    </ExplainScope>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  row: { gap: space[2], borderTopWidth: StyleSheet.hairlineWidth, paddingTop: space[3] },
  cells: { gap: space[2] },
  cell: { gap: 2 },
  inline: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', gap: space[1] },
});
