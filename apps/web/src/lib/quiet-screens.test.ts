import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";
import { QUIET_HIDDEN_PATHS, QUIET_KEPT_PATHS, quietPathMatches, type QuietPath } from "./quiet";

/**
 * F11's walker over every page of the web app. Each page is either hidden during Quiet Mode (its screen is about current
 * prices, lines or opportunities) or kept with a reason; a page added later, by any item, fails here until someone
 * decides. Each hidden page must check Quiet Mode as the first statement of its default export (and of
 * `generateMetadata`), so a paused page fetches nothing and nothing of it reaches the HTML or the flight data.
 */
const APP_DIR = path.resolve(__dirname, "..", "app");

function* pages(dir: string): Generator<string> {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* pages(full);
    else if (entry.name === "page.tsx" || entry.name === "page.ts") yield full;
  }
}

/** The route of a page file: route groups `(name)` dropped, dynamic segments kept as written (`[id]`). */
function routeOf(file: string): string {
  const segments = path
    .relative(APP_DIR, path.dirname(file))
    .split(path.sep)
    .filter((segment) => segment !== "" && !/^\(.*\)$/.test(segment));
  return `/${segments.join("/")}`;
}

const PAGES = [...pages(APP_DIR)].map((file) => ({ file, route: routeOf(file) }));

function matching(route: string): { hidden: QuietPath[]; kept: QuietPath[] } {
  return {
    hidden: QUIET_HIDDEN_PATHS.filter((entry) => quietPathMatches(entry, route)),
    kept: QUIET_KEPT_PATHS.filter((entry) => quietPathMatches(entry, route)),
  };
}

function exported(source: ts.SourceFile, name: "default" | "generateMetadata"): ts.FunctionDeclaration | null {
  for (const statement of source.statements) {
    if (!ts.isFunctionDeclaration(statement)) continue;
    const modifiers = ts.getModifiers(statement) ?? [];
    const isExport = modifiers.some((m) => m.kind === ts.SyntaxKind.ExportKeyword);
    const isDefault = modifiers.some((m) => m.kind === ts.SyntaxKind.DefaultKeyword);
    if (!isExport) continue;
    if (name === "default" ? isDefault : statement.name?.text === name) return statement;
  }
  return null;
}

/** The first statement of a function, as source text with its whitespace collapsed. */
function firstStatement(source: ts.SourceFile, fn: ts.FunctionDeclaration | null): string | null {
  const first = fn?.body?.statements[0];
  return first ? first.getText(source).replace(/\s+/g, " ") : null;
}

const GUARD = "if (await quietPaused()) return <QuietScreen />;";
const METADATA_GUARD = "if (await quietPaused()) return QUIET_METADATA;";

describe("the Quiet Mode screen lists", () => {
  it("finds the pages", () => {
    expect(PAGES.length).toBeGreaterThan(40);
    expect(PAGES.map((p) => p.route)).toContain("/app/odds");
    expect(PAGES.map((p) => p.route)).toContain("/blog/[slug]");
  });

  it("classifies every page exactly once: hidden, or kept with a reason", () => {
    const problems: string[] = [];
    for (const { route } of PAGES) {
      const { hidden, kept } = matching(route);
      if (hidden.length + kept.length !== 1) problems.push(`${route}: ${hidden.length} hidden and ${kept.length} kept entries match`);
    }
    expect(problems).toEqual([]);
    for (const entry of QUIET_KEPT_PATHS) expect(entry.reason.trim(), entry.path).not.toBe("");
  });

  it("has no entry that matches no page", () => {
    const routes = PAGES.map((p) => p.route);
    const unused = [...QUIET_HIDDEN_PATHS, ...QUIET_KEPT_PATHS].filter((entry) => !routes.some((route) => quietPathMatches(entry, route)));
    expect(unused).toEqual([]);
  });

  it("starts every hidden page, and its generateMetadata, with the Quiet Mode check", () => {
    const hiddenPages = PAGES.filter((p) => matching(p.route).hidden.length > 0);
    expect(hiddenPages.length).toBeGreaterThanOrEqual(QUIET_HIDDEN_PATHS.length);
    const problems: string[] = [];
    for (const { file, route } of hiddenPages) {
      const text = readFileSync(file, "utf8");
      const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
      const page = firstStatement(source, exported(source, "default"));
      if (page !== GUARD) problems.push(`${route}: the default export starts with ${JSON.stringify(page)}`);
      const metadata = exported(source, "generateMetadata");
      if (metadata && firstStatement(source, metadata) !== METADATA_GUARD) problems.push(`${route}: generateMetadata does not start with the check`);
      if (!/import \{ QuietScreen \} from "@\/components\/app\/quiet-screen";/.test(text)) problems.push(`${route}: QuietScreen is not imported from its module`);
    }
    expect(problems).toEqual([]);
  });

  it("never puts the check on a kept page", () => {
    const kept = PAGES.filter((p) => matching(p.route).kept.length > 0);
    for (const { file, route } of kept) expect(readFileSync(file, "utf8").includes("<QuietScreen"), route).toBe(false);
  });

  it("catches a hidden page whose check is not first", () => {
    const text = `import { QuietScreen } from "@/components/app/quiet-screen";\nexport default async function P() {\n  const rows = await api("/v1/events");\n  if (await quietPaused()) return <QuietScreen />;\n  return rows;\n}\n`;
    const source = ts.createSourceFile("page.tsx", text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
    expect(firstStatement(source, exported(source, "default"))).not.toBe(GUARD);
  });
});
