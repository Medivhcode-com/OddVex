import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { FEATURE_UNAVAILABLE, getEntitlements, getRecordsOverview, getTaxYearReport } from '@/api/client';
import { mayUse } from '@/api/entitlements';
import type { TaxYearReport } from '@/api/types';
import { Screen } from '@/components/screen';
import { Button, EmptyState, ErrorState, Notice, Panel, PanelHeading, SkeletonCards, Stat, StatGrid } from '@/components/states';
import { Txt } from '@/components/text';
import { useResource } from '@/hooks/use-resource';
import { useFlags } from '@/providers/flags';
import { openLogin, useSession } from '@/providers/session';
import { space } from '@/theme';

/**
 * The records pack on mobile (F05): the tax-year report, read only. Every figure is the API's text; this adds
 * a dollar sign and separators and does no arithmetic. Import and export are on the web: the app has no file
 * picker or share module, and adding one is a native build.
 */

export const TIME_ZONES = [
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Phoenix',
  'America/Los_Angeles',
  'America/Anchorage',
  'Pacific/Honolulu',
  'UTC',
] as const;

export const WEB_ONLY_LINE = 'Import statements and download the preparer packet on the web.';
export const PREMIUM_LINE = 'Records and tax is included with Premium.';

/** "1145.45" as "$1,145.45", "-50.00" as "−$50.00": text only. */
export function dollars(amount: string | null | undefined): string {
  if (amount === null || amount === undefined) return '—';
  const match = /^(-?)(\d+)\.(\d{2})$/.exec(amount);
  if (!match) return amount;
  const [, sign, whole, cents] = match;
  return `${sign ? '−' : ''}$${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}.${cents}`;
}

const BOOK_STATUS: Record<string, string> = {
  match: 'Matches the statement',
  net_matches: 'Net matches; some days split differently',
  total_matches: 'Totals match; some days differ',
  differs: 'Differs from the statement',
  no_statement: 'No statement imported',
};
const DAY_STATUS: Record<string, string> = {
  match: 'Matches',
  net_matches: 'Net matches, split differs',
  differs: 'Differs',
  not_covered: 'No statement',
};

/** The loss cap's label, with the rule's fraction as the API sends it ("0.90"): no arithmetic, no fixed rule. */
export function lossCapLabel(lossFraction: string | null): string {
  return lossFraction ? `Loss cap (${lossFraction} × losses)` : 'Loss cap';
}

export function bookStatusText(status: string): string {
  return BOOK_STATUS[status] ?? status;
}

export function dayStatusText(status: string): string {
  return DAY_STATUS[status] ?? status;
}

export function deviceZone(): string {
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  return (TIME_ZONES as readonly string[]).includes(zone) ? zone : 'America/New_York';
}

function Report({ report }: { report: TaxYearReport }) {
  const [open, setOpen] = useState<string | null>(null);
  const t = report.totals;
  const books = [...new Set(report.days.map((day) => day.sportsbook))];
  return (
    <>
      <Panel>
        <View style={styles.block}>
          <PanelHeading title={`Tax year ${report.tax_year}`} description={`${t.wagers} settled ${t.wagers === 1 ? 'bet' : 'bets'} in ${report.time_zone} days`} />
          <StatGrid>
            <Stat label="Winnings" value={dollars(t.winnings)} />
            <Stat label="Losses" value={dollars(t.losses)} hint="As a positive amount" />
            <Stat label="Net" value={dollars(t.net)} />
            <Stat label="Dated by placement" value={String(t.dated_by_placement)} />
          </StatGrid>
          <Txt variant="caption" tone="muted">{report.note}</Txt>
        </View>
      </Panel>

      {report.estimate ? (
        <Panel>
          <View style={styles.block}>
            <PanelHeading
              title={report.estimate.label}
              description={`From ${report.estimate.wagers} settled bets; ${report.estimate.wagers_without_amount} without an amount left out. Computed ${report.estimate.as_of.slice(0, 16).replace('T', ' ')} UTC.`}
            />
            {report.estimate.status === 'estimated' ? (
              <StatGrid>
                <Stat label="Deductible losses (estimate)" value={dollars(report.estimate.deductible_estimate)} />
                <Stat label={lossCapLabel(report.estimate.loss_fraction)} value={dollars(report.estimate.loss_cap)} />
              </StatGrid>
            ) : null}
            <Txt variant="secondary" tone="muted">{report.estimate.explanation}</Txt>
            {report.estimate.citation ? (
              <Txt variant="caption" tone="muted">{`Rule: ${report.estimate.citation}. Last checked ${report.estimate.checked_on}.`}</Txt>
            ) : null}
          </View>
        </Panel>
      ) : null}

      <Panel>
        <View style={styles.block}>
          <PanelHeading title="By sportsbook" description="Your tracker against the statements you imported, on the days they cover." />
          {report.by_sportsbook.length === 0 ? <Txt tone="muted">No settled bets or statements in this year.</Txt> : null}
          {report.by_sportsbook.map((book) => (
            <View key={book.sportsbook} accessible accessibilityLabel={`${book.sportsbook}: ${book.wagers} bets, winnings ${dollars(book.winnings)}, losses ${dollars(book.losses)}, net ${dollars(book.net)}. ${bookStatusText(book.status)}.`}>
              <Txt weight="semibold">{book.sportsbook}</Txt>
              <Txt variant="secondary" tone="muted">{`${book.wagers} bets · winnings ${dollars(book.winnings)} · losses ${dollars(book.losses)} · net ${dollars(book.net)}`}</Txt>
              <Txt variant="secondary">{bookStatusText(book.status)}{book.covered_days ? ` · difference ${dollars(book.difference_net)}` : ''}</Txt>
            </View>
          ))}
        </View>
      </Panel>

      <Panel>
        <View style={styles.block}>
          <PanelHeading title="Missing periods" description={`Days no imported statement covers, through ${report.through}.`} />
          {report.missing_periods.length === 0 ? <Txt tone="muted">Every day is covered by a statement.</Txt> : null}
          {report.missing_periods.map((gap) => (
            <Txt key={`${gap.sportsbook}-${gap.start}`} variant="secondary">{`${gap.sportsbook}: ${gap.start} to ${gap.end}, ${gap.days} days, ${gap.wagers} bets`}</Txt>
          ))}
        </View>
      </Panel>

      {books.map((book) => (
        <Panel key={book}>
          <View style={styles.block}>
            <Button label={open === book ? `Hide days at ${book}` : `Show days at ${book}`} variant="secondary" onPress={() => setOpen(open === book ? null : book)} />
            {open === book
              ? report.days
                  .filter((day) => day.sportsbook === book)
                  .map((day) => (
                    <Txt key={day.date} variant="secondary">{`${day.date}: ${day.wagers} bets, net ${dollars(day.net)} · ${dayStatusText(day.status)}`}</Txt>
                  ))
              : null}
          </View>
        </Panel>
      ))}
    </>
  );
}

function SignedIn({ userId }: { userId: string }) {
  const [zone, setZone] = useState(deviceZone);
  const [year, setYear] = useState<number | null>(null);
  const entitlements = useResource(`entitlements:${userId}`, getEntitlements);
  const overview = useResource(`records-overview:${userId}:${zone}`, (signal) => getRecordsOverview(zone, signal));
  const chosen = year ?? overview.data?.current_tax_year ?? null;
  const allowed = mayUse(entitlements.data, 'records_pack');
  const report = useResource(`records-report:${userId}:${zone}:${chosen ?? 'none'}:${allowed}`, (signal) =>
    allowed && chosen !== null ? getTaxYearReport(chosen, zone, signal) : Promise.resolve(null),
  );

  if (overview.status === 'error') return <ErrorState error={overview.error} onRetry={overview.reload} />;
  if (overview.status === 'loading' || entitlements.status === 'loading') return <SkeletonCards label="Loading your records" count={2} />;
  return (
    <>
      <Txt variant="secondary" tone="muted">{WEB_ONLY_LINE}</Txt>
      <Panel>
        <View style={styles.block}>
          <PanelHeading title="Tax year" />
          <View style={styles.row}>
            {(overview.data?.tax_years ?? []).map((option) => (
              <Button key={option} label={String(option)} compact variant={option === chosen ? 'primary' : 'secondary'} selected={option === chosen} onPress={() => setYear(option)} />
            ))}
          </View>
          <PanelHeading title="Time zone for days" />
          <View style={styles.row}>
            {TIME_ZONES.map((option) => (
              <Button key={option} label={option.replace('America/', '').replace('Pacific/', '').replace('_', ' ')} compact variant={option === zone ? 'primary' : 'secondary'} selected={option === zone} onPress={() => setZone(option)} />
            ))}
          </View>
        </View>
      </Panel>
      {!allowed ? <Notice title={PREMIUM_LINE} text="Statements you imported stay in your account and its export." /> : null}
      {report.status === 'error' ? <ErrorState error={report.error} onRetry={report.reload} /> : null}
      {allowed && report.status === 'loading' ? <SkeletonCards label="Loading the report" count={2} /> : null}
      {report.data ? <Report report={report.data} /> : null}
    </>
  );
}

export function RecordsScreen() {
  const session = useSession();
  const flags = useFlags();
  if (session.status === 'loading' || flags.status === 'loading') {
    return (
      <Screen>
        <SkeletonCards label="Checking your account" count={2} />
      </Screen>
    );
  }
  if (!session.user) {
    return (
      <Screen>
        <EmptyState title="Log in to see your records" body="Records are built from the bets you track, which are private to your account.">
          <Button label="Log in" variant="secondary" onPress={openLogin} />
        </EmptyState>
      </Screen>
    );
  }
  // The route (and its deep link) exists whatever the flag says; while records_pack is off it asks nothing.
  if (!flags.isOn('records_pack')) {
    return (
      <Screen>
        <EmptyState title={FEATURE_UNAVAILABLE} body="Records and tax is not switched on." />
      </Screen>
    );
  }
  return (
    <Screen>
      <SignedIn userId={session.user.id} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  block: { gap: space[3] },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: space[2] },
});
