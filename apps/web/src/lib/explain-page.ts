import "server-only";
import { withQuery } from "@/lib/api";
import { readExplainParam } from "@/lib/explain";
import { flagOn, getFlags } from "@/lib/flags";

export type ExplainMode = {
  /** The `tap_to_explain` flag is on: figures are explainable. */
  enabled: boolean;
  /** The id from `?explain=` while explanation mode is on, else null. */
  open: string | null;
  /** Explanation mode is on: fetch with `provenance=true`, show the banner, no live refresh. */
  explaining: boolean;
  /** The page's path and query without `explain`. */
  base: string;
  /** The query to add to every request of the screen: `{ provenance: true }` in explanation mode. */
  query: { provenance?: boolean };
};

/** The explanation state of a market page from its search parameters (F07). */
export async function explainMode(pathname: string, params: Record<string, string | string[] | undefined>): Promise<ExplainMode> {
  const enabled = flagOn(await getFlags(), "tap_to_explain");
  const open = enabled ? readExplainParam(params.explain) : null;
  const rest: Record<string, string> = {};
  for (const [key, value] of Object.entries(params)) {
    const one = Array.isArray(value) ? value[0] : value;
    if (key !== "explain" && one !== undefined) rest[key] = one;
  }
  const explaining = open !== null;
  return { enabled, open, explaining, base: withQuery(pathname, rest), query: explaining ? { provenance: true } : {} };
}
