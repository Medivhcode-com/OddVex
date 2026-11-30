// Prints the user-facing strings of TypeScript files, one JSON object per line:
// {"file": <as given>, "line": <1-based>, "kind": <what it is>, "text": <the string>}.
//
//   node ts_strings.mjs <typescript package.json> < file-list
//
// Read by copy_guard.py, which decides what a banned phrase is. This helper only decides
// which strings a user can see. It parses with the TypeScript compiler the web app already
// installs (no new dependency), so JSX text, attributes and template literals are read as
// the compiler reads them, and comments are never strings.
//
// Scanned: JSX text, string literals and the text of template literals. Not scanned, each
// because a user never sees it as text:
//   - module specifiers (import/export ... from "x", import("x"), require("x"));
//   - literal types ("a" | "b" in a type);
//   - property names without a space ({ "x": 1 }, an identifier in quotes); a quoted
//     name with a space in it ({ "How do odds work?": ... }) reads as text and is scanned;
//   - on any element, the values of ALWAYS_SKIPPED (React's key, class names, styles,
//     URLs, test ids);
//   - on an intrinsic element only (<input>, <label>: a lowercase tag), the values of
//     INTRINSIC_SKIPPED (ids, input names and types, link and form targets). On a
//     component (<WatchButton name="this game" />) these are props the component may
//     render as text, so they are scanned.
// A file that does not parse is an error (exit 2): a file the guard cannot read is never
// passed as clean.

import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

// Never text, on any element: React's reserved key, and props that by convention hold a
// class list, a style, a URL or a test id.
const ALWAYS_SKIPPED = new Set(["key", "className", "style", "href", "src", "testID", "data-testid"]);

// Never text on an intrinsic (HTML) element; on a component they are ordinary props.
const INTRINSIC_SKIPPED = new Set([
  "id",
  "name",
  "type",
  "htmlFor",
  "rel",
  "target",
  "method",
  "action",
  "autoComplete",
  "inputMode",
  "lang",
]);

function attributeSkipped(attribute) {
  const name = attribute.name.getText();
  if (ALWAYS_SKIPPED.has(name)) return true;
  if (!INTRINSIC_SKIPPED.has(name)) return false;
  const element = attribute.parent && attribute.parent.parent; // JsxAttributes -> element
  const tag = element && element.tagName ? element.tagName.getText() : "";
  return /^[a-z]/.test(tag); // <input>, <my-element>; not <Field>, <Stack.Screen>
}

const [typescriptPackage] = process.argv.slice(2);
if (!typescriptPackage) {
  console.error("usage: node ts_strings.mjs <path to a package.json that depends on typescript> < files");
  process.exit(2);
}
let ts;
try {
  ts = createRequire(typescriptPackage)("typescript");
} catch (error) {
  console.error(`cannot load typescript from ${typescriptPackage}: ${error.message}`);
  process.exit(2);
}

const files = readFileSync(0, "utf8").split("\n").filter(Boolean);
const out = [];

function skipped(node) {
  const parent = node.parent;
  if (!parent) return false;
  if (ts.isImportDeclaration(parent) || ts.isExportDeclaration(parent)) return true;
  if (ts.isExternalModuleReference(parent)) return true;
  if (ts.isLiteralTypeNode(parent)) return true;
  if (ts.isImportTypeNode(parent)) return true;
  if (ts.isCallExpression(parent)) {
    const callee = parent.expression;
    if (callee.kind === ts.SyntaxKind.ImportKeyword) return true;
    if (ts.isIdentifier(callee) && callee.text === "require") return true;
  }
  if ((ts.isPropertyAssignment(parent) || ts.isPropertySignature(parent) || ts.isMethodDeclaration(parent)) && parent.name === node) {
    return !/\s/.test(node.text); // an identifier in quotes; a name with a space reads as text
  }
  if (ts.isJsxAttribute(parent) && attributeSkipped(parent)) return true;
  if (ts.isJsxExpression(parent) && parent.parent && ts.isJsxAttribute(parent.parent)) {
    if (attributeSkipped(parent.parent)) return true;
  }
  return false;
}

function inSkippedAttribute(node) {
  for (let current = node.parent; current; current = current.parent) {
    if (ts.isJsxAttribute(current)) return attributeSkipped(current);
    if (ts.isJsxElement(current) || ts.isJsxSelfClosingElement(current) || ts.isSourceFile(current)) return false;
  }
  return false;
}

// .tsx is TypeScript with JSX; .jsx and .js may hold JSX (React Native and Next.js both
// allow it in .js); .ts, .mjs and .cjs do not. A wrong kind would fail to parse (exit 2).
function scriptKind(file) {
  if (file.endsWith(".tsx")) return ts.ScriptKind.TSX;
  if (file.endsWith(".jsx") || file.endsWith(".js")) return ts.ScriptKind.JSX;
  if (file.endsWith(".mjs") || file.endsWith(".cjs")) return ts.ScriptKind.JS;
  return ts.ScriptKind.TS;
}

for (const file of files) {
  let text;
  try {
    text = readFileSync(file, "utf8");
  } catch (error) {
    console.error(`cannot read ${file}: ${error.message}`);
    process.exit(2);
  }
  const kind = scriptKind(file);
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind);
  if (source.parseDiagnostics && source.parseDiagnostics.length > 0) {
    const first = source.parseDiagnostics[0];
    const { line } = source.getLineAndCharacterOfPosition(first.start ?? 0);
    console.error(`cannot parse ${file}:${line + 1}: ${ts.flattenDiagnosticMessageText(first.messageText, " ")}`);
    process.exit(2);
  }
  const emit = (node, what, value) => {
    if (!value || !/\p{L}/u.test(value)) return; // a string with a letter of any script
    const { line } = source.getLineAndCharacterOfPosition(node.getStart(source));
    out.push(JSON.stringify({ file, line: line + 1, kind: what, text: value }));
  };
  const visit = (node) => {
    if (ts.isJsxText(node)) {
      emit(node, "jsx-text", node.getText(source));
    } else if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      if (!skipped(node) && !inSkippedAttribute(node)) emit(node, "string", node.text);
    } else if (ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) {
      if (!inSkippedAttribute(node)) emit(node, "template", node.text);
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
}
process.stdout.write(out.length ? `${out.join("\n")}\n` : "");
