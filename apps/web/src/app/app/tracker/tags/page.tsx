import type { Metadata } from "next";
import type { Schemas } from "@oddvex/types";
import { CsvTools, RuleManager, TagManager } from "@/components/app/bet-tags";
import { ExplainRoot } from "@/components/app/explain";
import { PageHeader } from "@/components/app/page-header";
import { TagResults, TagResultsFailed } from "@/components/app/tag-results";
import { ButtonLink, EmptyState, Notice, Panel, PanelHeader } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { PRIVACY_NOTE } from "@/lib/bet-tags";
import { flagOn, requireFlag } from "@/lib/flags";
import { mayUse } from "@/lib/may-use";
import { currentUser } from "@/lib/session";
import type { BetTagList, BetTagRule, TagResults as Results } from "@/lib/types";

export const metadata: Metadata = { title: "Bet tags" };

const DESCRIPTION = "Label your bets by why you placed them, by hand or with a rule, and see results per label.";

export default async function TagsPage() {
  const flags = await requireFlag("bet_tags");
  const user = await currentUser();
  if (!user) {
    return (
      <>
        <PageHeader title="Bet tags" description={DESCRIPTION} />
        <Panel>
          <EmptyState title="Log in to tag your bets" action={<ButtonLink href="/login?next=/app/tracker/tags">Log in</ButtonLink>}>
            {PRIVACY_NOTE}
          </EmptyState>
        </Panel>
      </>
    );
  }
  const [list, entitlements] = await Promise.all([
    api<BetTagList>("/v1/bet-tags", { auth: true }),
    api<Schemas["EntitlementsOut"]>("/v1/me/entitlements", { auth: true }).catch(() => null),
  ]);
  const rulesAllowed = mayUse(entitlements, "bet_tags.rules");
  // Results show here only while the analytics page (their usual place) is off: never on both.
  const resultsAllowed = mayUse(entitlements, "bet_tags.results");
  const resultsHere = resultsAllowed && !flagOn(flags, "tracker_analytics");
  // A failed read of the results shows one line in their place ("failed"); the rest of the page stays.
  const [rules, results] = await Promise.all([
    api<BetTagRule[]>("/v1/bet-tags/rules", { auth: true }),
    resultsHere ? api<Results>("/v1/bet-tags/results", { auth: true }).catch(() => "failed" as const) : Promise.resolve(null),
  ]);

  return (
    <ExplainRoot enabled={flagOn(flags, "tap_to_explain")} open={null} base="/app/tracker/tags">
      <PageHeader
        title="Bet tags"
        description={DESCRIPTION}
        actions={
          <ButtonLink href="/app/tracker" variant="secondary">
            Back to the tracker
          </ButtonLink>
        }
      />
      <div className="space-y-5">
        <Panel aria-labelledby="tags-heading">
          <PanelHeader id="tags-heading" title="Your tags" description={PRIVACY_NOTE} />
          <TagManager tags={list.tags} />
        </Panel>
        <Panel aria-labelledby="rules-heading">
          <PanelHeader id="rules-heading" title="Bulk rules" description="Give a tag to every bet that matches, past and newly synced." />
          {rulesAllowed ? (
            <RuleManager tags={list.tags} rules={rules} />
          ) : (
            <div className="px-4 py-4 sm:px-5">
              <Notice>Bulk rules are part of Premium. Rules you made before stay listed and keep their tags on your bets.</Notice>
              {rules.length ? <p className="mt-2 text-sm text-muted">{rules.length === 1 ? "1 rule" : `${rules.length} rules`} saved.</p> : null}
            </div>
          )}
        </Panel>
        {results === "failed" ? <TagResultsFailed /> : results ? <TagResults results={results} /> : null}
        {resultsAllowed && !resultsHere ? (
          <p className="text-sm text-muted">
            Results by tag are on the{" "}
            <a href="/app/tracker/analytics" className="underline">
              Analytics page
            </a>
            , with your other breakdowns.
          </p>
        ) : null}
        <Panel aria-labelledby="csv-heading">
          <PanelHeader id="csv-heading" title="CSV export and import" description="Your bets with their tags, in one file you can keep or bring back." />
          <CsvTools maxBodyBytes={list.limits.import_body_bytes} />
        </Panel>
      </div>
    </ExplainRoot>
  );
}
