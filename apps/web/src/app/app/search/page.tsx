import type { Metadata } from "next";
import { MarketSearch } from "@/components/app/market-search";
import { PageHeader } from "@/components/app/page-header";
import { Panel } from "@/components/ui/primitives";
import { requireFlag } from "@/lib/flags";
import { QuietScreen } from "@/components/app/quiet-screen";
import { quietPaused } from "@/lib/quiet-server";

export const metadata: Metadata = { title: "Search" };

/**
 * Market search (F13), behind the `market_search` flag: the standard not-found page while it is off. Hidden during
 * Quiet Mode (F11): it exists to open current market pages (OQ-110).
 */
export default async function SearchPage() {
  if (await quietPaused()) return <QuietScreen />;
  await requireFlag("market_search");
  return (
    <>
      <PageHeader
        title="Search"
        description="Type a player or a team and a market, such as a player's name and points, or two teams and spread. When more than one market fits, you choose. Search shows no prices."
      />
      <Panel className="p-4 sm:p-5">
        <MarketSearch />
      </Panel>
    </>
  );
}
