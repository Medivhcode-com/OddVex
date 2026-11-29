import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { entitlementOf, mayUse, type EntitlementsDocument } from "@/lib/may-use";

/**
 * P0.3, "one helper answers 'may this user use feature X' for API, web and mobile": the web
 * third. The table of expected answers is the one the API test and the mobile test read
 * (`data/fixtures/entitlements/contract.json`), and the documents are the bodies the API test
 * recorded and compares on every run (`responses.json`). So this helper is tested against
 * what the server really sends, for every account, feature and league.
 */
const FIXTURES = path.resolve(__dirname, "../../../../data/fixtures/entitlements");
const read = (name: string) => JSON.parse(readFileSync(path.join(FIXTURES, name), "utf8"));

type Answer = [boolean, number | null];
type Expected = Record<string, Record<string, Answer | Record<string, Answer>>>;
const contract = read("contract.json") as { leagues: string[]; expected: { enforced: Expected; preview: Expected } };
const responses = read("responses.json") as Record<"enforced" | "preview", Record<string, EntitlementsDocument>>;

function rows(mode: "enforced" | "preview", principal: string): [string, string, boolean, number | null][] {
  return Object.entries(contract.expected[mode][principal]).flatMap(([feature, value]) =>
    contract.leagues.map((league): [string, string, boolean, number | null] => {
      const [enabled, limit] = Array.isArray(value) ? value : value[league];
      return [feature, league, enabled, limit];
    }),
  );
}

describe("mayUse gives the server's answer for every fixture row", () => {
  let checked = 0;
  for (const mode of ["enforced", "preview"] as const) {
    for (const principal of Object.keys(responses[mode])) {
      it(`${mode}: ${principal}`, () => {
        const document = responses[mode][principal];
        for (const [feature, league, enabled, limit] of rows(mode, principal)) {
          const where = `${feature} ${league || "(no league)"}`;
          expect(mayUse(document, feature, league || undefined), where).toBe(enabled);
          expect(entitlementOf(document, feature, league || undefined), where).toEqual({ enabled, limit });
          checked += 1;
        }
      });
    }
  }

  it("covered every signed-in account in the table", () => {
    // 10 accounts enforced and 4 in preview, 6 features, 3 leagues each.
    expect(checked).toBe((10 + 4) * 6 * 3);
    expect(Object.keys(responses.enforced).sort()).toEqual(Object.keys(contract.expected.enforced).filter((name) => name !== "visitor").sort());
  });

  it("does not decide from the plan", () => {
    // A Premium plan is refused a Pro-only feature; a free plan with an NFL pass is allowed the NFL part.
    expect(responses.enforced.premium_plan.plan).toBe("premium");
    expect(mayUse(responses.enforced.premium_plan, "fx.pro_only")).toBe(false);
    expect(responses.enforced.nfl_pass.plan).toBe("free");
    expect(mayUse(responses.enforced.nfl_pass, "fx.league_premium", "nfl")).toBe(true);
    expect(mayUse(responses.enforced.nfl_pass, "fx.league_premium", "nba")).toBe(false);
    expect(mayUse(responses.enforced.nfl_pass, "fx.league_premium")).toBe(false);
  });
});

describe("mayUse says no when it cannot read an answer", () => {
  const document = responses.enforced.premium_plan;

  it("a visitor (no document) gets no for every fixture row, as from the API's require forms", () => {
    // The API's require_entitlement answers a visitor 401 in every row, even where ent.check() gives the
    // free column (fx.all, fx.tiered): a part open to visitors must not be gated with mayUse.
    for (const mode of ["enforced", "preview"] as const) {
      const visitorRows = rows(mode, "visitor");
      expect(visitorRows.some(([, , enabled]) => enabled)).toBe(true);
      for (const [feature, league] of visitorRows) {
        expect(mayUse(null, feature, league || undefined), `${mode} ${feature} ${league}`).toBe(false);
      }
    }
  });

  it("no document: signed out, or the read failed", () => {
    // A visitor has no document. The API gives a visitor the free column only through ent.check(); this helper is for accounts.
    expect(mayUse(null, "fx.all")).toBe(false);
    expect(mayUse(undefined, "fx.all", "nfl")).toBe(false);
    expect(entitlementOf(null, "fx.all")).toEqual({ enabled: false, limit: null });
  });

  it("a feature the document does not have", () => {
    expect(mayUse(document, "fx.premium")).toBe(true);
    expect(mayUse(document, "fx.nope")).toBe(false);
    expect(mayUse(document, "constructor")).toBe(false);
    expect(mayUse(document, "toString", "nfl")).toBe(false);
  });

  it("a document that is not the expected shape", () => {
    expect(mayUse({} as EntitlementsDocument, "fx.all")).toBe(false);
    expect(mayUse({ plan: "premium", preview: true } as EntitlementsDocument, "fx.all")).toBe(false);
    const odd = { plan: "premium", preview: false, features: { "fx.all": { enabled: "yes" }, "fx.premium": null } } as unknown as EntitlementsDocument;
    expect(mayUse(odd, "fx.all")).toBe(false);
    expect(mayUse(odd, "fx.premium")).toBe(false);
  });

  it("a league name that is also a property of every object falls back to the account-wide answer", () => {
    expect(mayUse(responses.enforced.nfl_pass, "fx.league_premium", "constructor")).toBe(false);
    expect(mayUse(document, "fx.league_premium", "constructor")).toBe(true);
  });
});
