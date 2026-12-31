"use client";

/**
 * Bet tags (F15), the client parts: the tag picker on a bet, the tracker's tag filter, the
 * tags page's tag and rule managers and the CSV export and import. Every write goes to the
 * API through the bridge; the server decides what is allowed (plan, caps) and its message is
 * shown as it is. No odds arithmetic and no CSV parsing here (`lib/csv-records.ts` only
 * splits the file into parts).
 */
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { Button, Field, SelectField } from "@/components/ui/primitives";
import { importSummary, type ImportTally, PRIVACY_NOTE, SUGGESTIONS } from "@/lib/bet-tags";
import { clientApi, ClientApiError } from "@/lib/client-api";
import { csvParts, CsvTooLarge, exportFileName } from "@/lib/csv-records";
import type { BetTag, BetTagRule } from "@/lib/types";

const failure = (caught: unknown) => (caught instanceof ClientApiError ? caught.message : "That didn't work. Try again.");

/** "Tags" on a bet: a fieldset of checkboxes and Save (`PUT /v1/bets/{id}/tags`). */
export function BetTagPicker({ betId, label, tags, chosen }: { betId: string; label: string; tags: BetTag[]; chosen: string[] }) {
  const router = useRouter();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<string[]>(chosen);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) {
    return (
      <Button type="button" variant="secondary" size="sm" onClick={() => setOpen(true)} aria-label={`Tags for ${label}`}>
        Tags
      </Button>
    );
  }
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await clientApi(`/v1/bets/${betId}/tags`, { method: "PUT", body: { tag_ids: picked } });
      setOpen(false);
      router.refresh();
    } catch (caught) {
      setError(failure(caught));
    } finally {
      setBusy(false);
    }
  };
  return (
    <fieldset className="w-full rounded-cell border border-line p-3">
      <legend className="px-1 text-sm font-medium">Tags for {label}</legend>
      {tags.length === 0 ? (
        <p className="text-sm text-muted">
          No tags yet. <a href="/app/tracker/tags" className="underline">Create one</a>.
        </p>
      ) : (
        <ul className="flex flex-wrap gap-x-4 gap-y-1">
          {tags.map((tag) => (
            <li key={tag.id}>
              <label className="inline-flex min-h-11 items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={picked.includes(tag.id)}
                  onChange={(event) => setPicked(event.target.checked ? [...picked, tag.id] : picked.filter((one) => one !== tag.id))}
                />
                {tag.name}
              </label>
            </li>
          ))}
        </ul>
      )}
      {error ? (
        <p id={`${id}-error`} role="alert" className="mt-2 text-sm text-error">
          {error}
        </p>
      ) : null}
      <div className="mt-2 flex gap-2">
        <Button type="button" size="sm" onClick={save} disabled={busy}>
          Save tags
        </Button>
        <Button type="button" size="sm" variant="secondary" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </fieldset>
  );
}

/** "Show bets tagged": navigates to the tracker with `?tag=`. */
export function TagFilter({ tags, current }: { tags: BetTag[]; current: string | null }) {
  const router = useRouter();
  return (
    <SelectField
      id="tag-filter"
      label="Show bets tagged"
      value={current ?? ""}
      onChange={(event) => router.push(event.target.value ? `/app/tracker?tag=${encodeURIComponent(event.target.value)}` : "/app/tracker")}
      className="max-w-xs"
    >
      <option value="">All bets</option>
      {tags.map((tag) => (
        <option key={tag.id} value={tag.id}>
          {tag.name}
        </option>
      ))}
    </SelectField>
  );
}

function TagRow({ tag }: { tag: BetTag }) {
  const router = useRouter();
  const [mode, setMode] = useState<"idle" | "rename" | "delete">("idle");
  const [name, setName] = useState(tag.name);
  const [error, setError] = useState<string | null>(null);
  const run = async (action: () => Promise<unknown>) => {
    setError(null);
    try {
      await action();
      setMode("idle");
      router.refresh();
    } catch (caught) {
      setError(failure(caught));
    }
  };
  return (
    <li className="border-t border-line px-4 py-3 first:border-t-0 sm:px-5" data-testid="tag-row">
      {mode === "rename" ? (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void run(() => clientApi(`/v1/bet-tags/${tag.id}`, { method: "PATCH", body: { name } }));
          }}
        >
          <Field id={`rename-${tag.id}`} label={`New name for ${tag.name}`} value={name} maxLength={40} onChange={(event) => setName(event.target.value)} />
          <Button type="submit" size="sm">Save</Button>
          <Button type="button" size="sm" variant="secondary" onClick={() => setMode("idle")}>Cancel</Button>
        </form>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span>
            <span className="font-medium">{tag.name}</span>{" "}
            <span className="text-sm text-muted">
              {tag.bet_count} {tag.bet_count === 1 ? "bet" : "bets"}
            </span>
          </span>
          {mode === "delete" ? (
            <span className="flex flex-wrap items-center gap-2 text-sm">
              Delete {tag.name}? Its bets are kept.
              <Button type="button" size="sm" variant="danger" onClick={() => run(() => clientApi(`/v1/bet-tags/${tag.id}`, { method: "DELETE" }))}>
                Delete
              </Button>
              <Button type="button" size="sm" variant="secondary" onClick={() => setMode("idle")}>Cancel</Button>
            </span>
          ) : (
            <span className="flex gap-2">
              <Button type="button" size="sm" variant="secondary" onClick={() => setMode("rename")} aria-label={`Rename ${tag.name}`}>Rename</Button>
              <Button type="button" size="sm" variant="secondary" onClick={() => setMode("delete")} aria-label={`Delete ${tag.name}`}>Delete</Button>
            </span>
          )}
        </div>
      )}
      {error ? <p role="alert" className="mt-1 text-sm text-error">{error}</p> : null}
    </li>
  );
}

/** The tags page's list and create form. */
export function TagManager({ tags }: { tags: BetTag[] }) {
  const router = useRouter();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const create = async () => {
    setBusy(true);
    setError(null);
    try {
      await clientApi("/v1/bet-tags", { body: { name } });
      setName("");
      router.refresh();
    } catch (caught) {
      setError(failure(caught));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div>
      <form
        className="space-y-3 px-4 py-4 sm:px-5"
        onSubmit={(event) => {
          event.preventDefault();
          void create();
        }}
      >
        <Field id="tag-name" label="New tag" value={name} maxLength={40} hint={PRIVACY_NOTE} error={error ?? undefined} onChange={(event) => setName(event.target.value)} />
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-muted">Suggestions:</span>
          {SUGGESTIONS.map((suggestion) => (
            <Button key={suggestion} type="button" size="sm" variant="secondary" onClick={() => setName(suggestion === "Creator" ? "Creator: " : suggestion)}>
              {suggestion}
            </Button>
          ))}
        </div>
        <Button type="submit" disabled={busy}>Add tag</Button>
      </form>
      {tags.length === 0 ? null : <ul className="border-t border-line">{tags.map((tag) => <TagRow key={`${tag.id}-${tag.name}`} tag={tag} />)}</ul>}
    </div>
  );
}

const CONDITION_LABELS: Record<string, string> = { sportsbook: "Sportsbook", sport: "Sport", bet_type: "Bet type", market: "Market", source: "Source" };

function ruleText(rule: BetTagRule): string {
  return Object.entries(rule.conditions)
    .filter(([, value]) => value !== null && value !== undefined)
    .map(([key, value]) => `${CONDITION_LABELS[key] ?? key} is ${String(value)}`)
    .join(" and ");
}

/** Bulk rules: create, list, apply to past bets, delete. New synced bets are tagged by the server. */
export function RuleManager({ tags, rules }: { tags: BetTag[]; rules: BetTagRule[] }) {
  const router = useRouter();
  const [tagId, setTagId] = useState(tags[0]?.id ?? "");
  const [text, setText] = useState({ sportsbook: "", sport: "", market: "" });
  const [betType, setBetType] = useState("");
  const [source, setSource] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const names = new Map(tags.map((tag) => [tag.id, tag.name]));

  const run = async (action: () => Promise<string>) => {
    setError(null);
    setStatus(null);
    try {
      setStatus(await action());
      router.refresh();
    } catch (caught) {
      setError(failure(caught));
    }
  };
  const linked = (count: number) => `Tagged ${count} ${count === 1 ? "bet" : "bets"}.`;
  const create = () =>
    run(async () => {
      const conditions: Record<string, string> = {};
      for (const [key, value] of Object.entries(text)) if (value.trim()) conditions[key] = value.trim();
      if (betType) conditions.bet_type = betType;
      if (source) conditions.source = source;
      const created = await clientApi<{ applied: { linked: number } | null }>("/v1/bet-tags/rules", { body: { tag_id: tagId, conditions, apply_to_existing: true } });
      return `Rule added. ${linked(created.applied?.linked ?? 0)}`;
    });

  if (tags.length === 0) return <p className="px-4 py-4 text-sm text-muted sm:px-5">Add a tag first, then a rule that gives it to matching bets.</p>;
  return (
    <div>
      <form
        className="grid gap-3 px-4 py-4 sm:grid-cols-2 sm:px-5"
        onSubmit={(event) => {
          event.preventDefault();
          void create();
        }}
      >
        <SelectField id="rule-tag" label="Give this tag" value={tagId} onChange={(event) => setTagId(event.target.value)}>
          {tags.map((tag) => (
            <option key={tag.id} value={tag.id}>{tag.name}</option>
          ))}
        </SelectField>
        <Field id="rule-sportsbook" label="Sportsbook is" maxLength={80} value={text.sportsbook} onChange={(event) => setText({ ...text, sportsbook: event.target.value })} />
        <Field id="rule-sport" label="Sport is" maxLength={32} value={text.sport} onChange={(event) => setText({ ...text, sport: event.target.value })} />
        <Field id="rule-market" label="A leg's market is" maxLength={40} value={text.market} onChange={(event) => setText({ ...text, market: event.target.value })} />
        <SelectField id="rule-bet-type" label="Bet type is" value={betType} onChange={(event) => setBetType(event.target.value)}>
          <option value="">Any</option>
          <option value="straight">Straight</option>
          <option value="parlay">Parlay</option>
          <option value="sgp">Same-game parlay</option>
          <option value="future">Future</option>
        </SelectField>
        <SelectField id="rule-source" label="Entered" value={source} onChange={(event) => setSource(event.target.value)}>
          <option value="">Either way</option>
          <option value="manual">By hand</option>
          <option value="sync">By sync</option>
        </SelectField>
        <div className="sm:col-span-2">
          <p className="mb-2 text-sm text-muted">Text matches whatever the case. The rule tags matching past bets now and new synced bets as they arrive.</p>
          <Button type="submit">Add rule</Button>
        </div>
      </form>
      <p role="status" aria-live="polite" className="px-4 text-sm sm:px-5">{status}</p>
      {error ? <p role="alert" className="px-4 text-sm text-error sm:px-5">{error}</p> : null}
      {rules.length ? (
        <ul className="mt-2 border-t border-line">
          {rules.map((rule) => (
            <li key={rule.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-3 first:border-t-0 sm:px-5" data-testid="rule-row">
              <span className="text-sm">
                <span className="font-medium">{names.get(rule.tag_id) ?? "A deleted tag"}</span>: {ruleText(rule)}
              </span>
              <span className="flex gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  onClick={() => run(async () => linked((await clientApi<{ linked: number }>(`/v1/bet-tags/rules/${rule.id}/apply`, { body: {} })).linked))}
                >
                  Apply to past bets
                </Button>
                <Button type="button" size="sm" variant="secondary" onClick={() => run(async () => (await clientApi(`/v1/bet-tags/rules/${rule.id}`, { method: "DELETE" }), "Rule deleted."))}>
                  Delete
                </Button>
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

type Page = { csv: string; next_cursor: string | null };
type Problem = { row: number; column: string; message: string };

/** Export every bet to the tracker's CSV, and import such a file (in parts) into this account. */
export function CsvTools({ maxBodyBytes }: { maxBodyBytes: number }) {
  const router = useRouter();
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const exportAll = async () => {
    setBusy(true);
    setStatus("Exporting…");
    try {
      let text = "";
      let cursor: string | null = null;
      do {
        const page: Page = await clientApi<Page>(`/v1/bets/export-csv${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`);
        text += page.csv;
        cursor = page.next_cursor;
      } while (cursor);
      const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = exportFileName(new Date());
      link.click();
      URL.revokeObjectURL(url);
      setStatus("Export saved.");
    } catch (caught) {
      setStatus(failure(caught));
    } finally {
      setBusy(false);
    }
  };

  const importFile = async (file: File) => {
    setBusy(true);
    setStatus("Importing…");
    const tally: ImportTally = { imported: 0, duplicates: 0, tags_linked_to_duplicates: 0, tags_skipped_full: 0 };
    try {
      for (const part of csvParts(await file.text(), maxBodyBytes)) {
        const result = await clientApi<ImportTally>("/v1/bets/import-csv", { body: { csv: part.csv, first_row: part.firstRow } });
        tally.imported += result.imported;
        tally.duplicates += result.duplicates;
        tally.tags_linked_to_duplicates += result.tags_linked_to_duplicates;
        tally.tags_skipped_full += result.tags_skipped_full;
      }
      setStatus(importSummary(tally));
      router.refresh();
    } catch (caught) {
      if (caught instanceof CsvTooLarge) setStatus(caught.message);
      else if (caught instanceof ClientApiError && caught.code === "csv_invalid") {
        const first = (caught.details as { problems?: Problem[] } | undefined)?.problems?.[0];
        const done = tally.imported ? ` ${importSummary(tally)} before this part.` : "";
        setStatus(first ? `${caught.message} Row ${first.row}${first.column ? `, ${first.column}` : ""}: ${first.message}${done}` : caught.message);
      } else setStatus(failure(caught));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3 px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="secondary" onClick={exportAll} disabled={busy}>
          Export CSV
        </Button>
        <label className="inline-flex min-h-11 items-center gap-2 text-sm font-medium">
          Import CSV
          <input
            type="file"
            accept=".csv,text/csv"
            disabled={busy}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void importFile(file);
              event.target.value = "";
            }}
          />
        </label>
      </div>
      <p className="text-sm text-muted">The file has one row per bet with its tags. Bets already in your account are skipped; tags added to them in the file are added.</p>
      <p role="status" aria-live="polite" className="text-sm" data-testid="csv-status">
        {status}
      </p>
    </div>
  );
}
