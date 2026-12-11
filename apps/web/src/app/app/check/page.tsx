import type { Metadata } from "next";
import { CheckSlip } from "@/components/app/check-slip";
import { PageHeader } from "@/components/app/page-header";
import { ButtonLink, EmptyState, Panel } from "@/components/ui/primitives";
import { flagOn, requireFlag } from "@/lib/flags";
import { currentUser } from "@/lib/session";
import { QuietScreen } from "@/components/app/quiet-screen";
import { quietPaused } from "@/lib/quiet-server";

export const metadata: Metadata = { title: "Check my bet" };

const DESCRIPTION =
  "Paste a bet slip to see each leg's fair price, the best price available and what the offered price costs per $100. Any leg OddVex cannot match with certainty is shown as cannot price, never guessed.";

export default async function CheckPage() {
  if (await quietPaused()) return <QuietScreen />;
  const flags = await requireFlag("check_my_bet");
  const user = await currentUser();
  if (!user) {
    return (
      <>
        <PageHeader title="Check my bet" description={DESCRIPTION} />
        <Panel>
          <EmptyState
            title="Log in to check a slip"
            action={
              <div className="flex gap-3">
                <ButtonLink href="/signup?next=/app/check">Create an account</ButtonLink>
                <ButtonLink href="/login?next=/app/check" variant="secondary">
                  Log in
                </ButtonLink>
              </div>
            }
          >
            The slip is checked and not stored.
          </EmptyState>
        </Panel>
      </>
    );
  }
  return (
    <>
      <PageHeader title="Check my bet" description={DESCRIPTION} />
      <CheckSlip archive={flagOn(flags, "snapshot_archive")} />
    </>
  );
}
