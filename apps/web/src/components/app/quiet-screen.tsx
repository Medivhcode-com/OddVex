import { PageHeader } from "@/components/app/page-header";
import { QuietActions, QuietSeen } from "@/components/app/quiet";
import { formatDay } from "@/lib/format";
import { QUIET_PAUSED_TEXT, QUIET_PAUSED_TITLE, QUIET_PLAN_BANNER, quietEnds } from "@/lib/quiet";
import { quietState } from "@/lib/quiet-server";

/**
 * What a hidden screen renders while Quiet Mode is on (F11), in place of the page: the page has not fetched anything. It
 * hands the read to the shell's provider, so the banner follows on the next screen that stays reachable.
 */
export async function QuietScreen() {
  const load = await quietState();
  const quiet = load.state === "ready" ? load.quiet : null;
  const ends = quiet && !quiet.own_break ? quietEnds(quiet.until, formatDay) : "";
  return (
    <section data-testid="quiet-screen" className="max-w-2xl">
      <QuietSeen load={load} />
      <PageHeader title={QUIET_PAUSED_TITLE} description={QUIET_PAUSED_TEXT} />
      {quiet && !quiet.own_break ? <p className="mb-3 text-sm">{ends ? `${QUIET_PLAN_BANNER} ${ends}` : QUIET_PLAN_BANNER}</p> : null}
      <QuietActions end={quiet?.own_break ?? false} />
    </section>
  );
}
