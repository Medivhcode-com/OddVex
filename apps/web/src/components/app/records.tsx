"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import type { Schemas } from "@oddvex/types";
import { Button, Field, Notice, SelectField } from "@/components/ui/primitives";
import { ClientApiError, clientApi } from "@/lib/client-api";
import { base64Bytes, deviceTimeZone, importProblems, importTooLarge, recordsErrorText, type RecordsOverview, type StatementOut } from "@/lib/records";

/** With no zone in the address, switch to the device's zone once when the report offers it. Always visible and changeable. */
export function DeviceTimeZone({ current }: { current: string }) {
  const router = useRouter();
  useEffect(() => {
    const zone = deviceTimeZone(Intl.DateTimeFormat().resolvedOptions().timeZone);
    if (zone !== current) {
      const url = new URL(window.location.href);
      url.searchParams.set("tz", zone);
      router.replace(`${url.pathname}${url.search}`, { scroll: false });
    }
  }, [current, router]);
  return null;
}

function errorText(caught: unknown): { text: string; problems: string[] } {
  if (caught instanceof ClientApiError) return { text: recordsErrorText(caught.status, caught.code, caught.message), problems: importProblems(caught.details) };
  return { text: "Something went wrong. Try again.", problems: [] };
}

export function RecordsExport({ year, tz }: { year: number; tz: string }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function download(format: "pdf" | "csv_days" | "csv_wagers") {
    setBusy(format);
    setError(null);
    try {
      const file = await clientApi<Schemas["RecordsExportOut"]>(`/v1/records/tax-years/${year}/export?tz=${encodeURIComponent(tz)}&format=${format}`);
      const bytes = base64Bytes(file.content_base64);
      const url = URL.createObjectURL(new Blob([bytes.buffer as ArrayBuffer], { type: file.media_type }));
      const link = document.createElement("a");
      link.href = url;
      link.download = file.filename;
      link.click();
      URL.revokeObjectURL(url);
    } catch (caught) {
      setError(errorText(caught).text);
    } finally {
      setBusy(null);
    }
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-3">
        <Button type="button" onClick={() => download("pdf")} disabled={busy !== null}>{busy === "pdf" ? "Preparing PDF" : "Download PDF"}</Button>
        <Button type="button" variant="secondary" onClick={() => download("csv_days")} disabled={busy !== null}>{busy === "csv_days" ? "Preparing CSV" : "Days as CSV"}</Button>
        <Button type="button" variant="secondary" onClick={() => download("csv_wagers")} disabled={busy !== null}>{busy === "csv_wagers" ? "Preparing CSV" : "Bets as CSV"}</Button>
      </div>
      <div aria-live="polite">{error ? <Notice tone="error" role="status">{error}</Notice> : null}</div>
    </div>
  );
}

function StatementList({ statements }: { statements: StatementOut[] }) {
  const router = useRouter();
  const [message, setMessage] = useState<string | null>(null);
  async function remove(statement: StatementOut) {
    if (!window.confirm(`Delete "${statement.label}" and its ${statement.rows} lines?`)) return;
    try {
      await clientApi(`/v1/records/statements/${statement.id}`, { method: "DELETE" });
      setMessage(`Deleted "${statement.label}".`);
      router.refresh();
    } catch (caught) {
      setMessage(errorText(caught).text);
    }
  }
  if (statements.length === 0) return <p className="text-sm text-muted">No statements imported yet.</p>;
  return (
    <div className="space-y-2">
      <ul className="divide-y divide-line rounded-cell border border-line">
        {statements.map((statement) => (
          <li key={statement.id} className="flex flex-wrap items-center justify-between gap-3 px-3 py-2.5 text-sm">
            <div className="min-w-0">
              <p className="font-medium">{statement.label}</p>
              <p className="text-muted">
                {statement.sportsbooks.join(", ")}, {statement.period_start} to {statement.period_end}, {statement.rows} {statement.rows === 1 ? "line" : "lines"}
              </p>
              {statement.unmatched_sportsbooks.length ? <p className="text-warn">Not in your tracker: {statement.unmatched_sportsbooks.join(", ")}. Check the spelling.</p> : null}
            </div>
            <Button type="button" variant="secondary" size="sm" onClick={() => remove(statement)} aria-label={`Delete ${statement.label}`}>Delete</Button>
          </li>
        ))}
      </ul>
      <div aria-live="polite">{message ? <p className="text-sm text-muted">{message}</p> : null}</div>
    </div>
  );
}

type Mapping = { date: string; amount: "profit" | "stake_payout"; profit: string; stake: string; payout: string; sportsbookColumn: string };

export function RecordsImport({ overview, allowed }: { overview: RecordsOverview; allowed: boolean }) {
  const router = useRouter();
  const [csv, setCsv] = useState<string | null>(null);
  const [fileName, setFileName] = useState("");
  const [delimiter, setDelimiter] = useState<"," | ";" | "\t">(",");
  const [headers, setHeaders] = useState<string[]>([]);
  const [map, setMap] = useState<Mapping>({ date: "", amount: "profit", profit: "", stake: "", payout: "", sportsbookColumn: "" });
  const [bookMode, setBookMode] = useState<"one" | "column">("one");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ tone: "accent" | "warn" | "error"; text: string; problems: string[] } | null>(null);

  async function readHeaders(text: string, chosen: string) {
    setHeaders([]);
    if (text.length > overview.limits.csv_characters) {
      setResult({ tone: "error", text: importTooLarge({ csv: text }, overview.limits) ?? "", problems: [] });
      return;
    }
    try {
      const out = await clientApi<Schemas["StatementHeadersOut"]>("/v1/records/statement-headers", { body: { csv: text, delimiter: chosen } });
      setHeaders(out.headers);
      setResult({ tone: "accent", text: `${out.data_rows} data ${out.data_rows === 1 ? "row" : "rows"} found. Choose the columns below.`, problems: [] });
    } catch (caught) {
      setResult({ tone: "error", ...errorText(caught) });
    }
  }

  async function chooseFile(file: File | undefined) {
    setResult(null);
    if (!file) return;
    const text = await file.text();
    setFileName(file.name);
    setCsv(text);
    await readHeaders(text, delimiter);
  }

  async function submit(form: HTMLFormElement) {
    if (csv === null) return;
    const data = new FormData(form);
    const columns =
      map.amount === "profit"
        ? { date: map.date, profit: map.profit, sportsbook: bookMode === "column" ? map.sportsbookColumn : null }
        : { date: map.date, stake: map.stake, payout: map.payout, sportsbook: bookMode === "column" ? map.sportsbookColumn : null };
    const body = {
      label: String(data.get("label") ?? "").trim() || fileName || "Imported file",
      kind: String(data.get("kind")),
      sportsbook: bookMode === "one" ? String(data.get("sportsbook") ?? "").trim() : null,
      period_start: String(data.get("period_start")),
      period_end: String(data.get("period_end")),
      delimiter,
      date_format: String(data.get("date_format")),
      columns,
      csv,
    };
    const tooLarge = importTooLarge(body, overview.limits);
    if (tooLarge) {
      setResult({ tone: "error", text: tooLarge, problems: [] });
      return;
    }
    setBusy(true);
    setResult(null);
    try {
      const out = await clientApi<StatementOut>("/v1/records/statements", { body });
      const unmatched = out.unmatched_sportsbooks.length ? ` Not in your tracker: ${out.unmatched_sportsbooks.join(", ")}. Check the spelling, or those bets show as missing.` : "";
      setResult({ tone: unmatched ? "warn" : "accent", text: `Imported ${out.rows} ${out.rows === 1 ? "line" : "lines"} from "${out.label}".${unmatched}`, problems: [] });
      setCsv(null);
      setHeaders([]);
      form.reset();
      router.refresh();
    } catch (caught) {
      setResult({ tone: "error", ...errorText(caught) });
    } finally {
      setBusy(false);
    }
  }

  const columnSelect = (id: string, label: string, value: string, set: (v: string) => void) => (
    <SelectField id={id} label={label} value={value} onChange={(event) => set(event.target.value)} required>
      <option value="">Choose a column</option>
      {headers.map((name) => (
        <option key={name} value={name}>{name}</option>
      ))}
    </SelectField>
  );

  return (
    <div className="space-y-5">
      <StatementList statements={overview.statements} />
      <p className="text-sm text-muted">
        {overview.used.statements} of {overview.limits.statements} statements and {overview.used.rows} of {overview.limits.rows} lines used. One file can hold up to {overview.limits.rows_per_statement} lines; split a larger file by month.
      </p>
      {allowed ? (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            void submit(event.currentTarget);
          }}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="records-file" className="mb-1.5 block text-sm font-medium">CSV file</label>
              <input id="records-file" type="file" accept=".csv,text/csv,text/plain" onChange={(event) => void chooseFile(event.target.files?.[0])} className="block w-full text-sm" />
            </div>
            <SelectField
              id="records-delimiter"
              label="Separator"
              value={delimiter}
              onChange={(event) => {
                const chosen = event.target.value as "," | ";" | "\t";
                setDelimiter(chosen);
                if (csv !== null) void readHeaders(csv, chosen);
              }}
            >
              <option value=",">Comma</option>
              <option value=";">Semicolon</option>
              <option value={"\t"}>Tab</option>
            </SelectField>
          </div>
          {headers.length ? (
            <>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field id="records-label" name="label" label="Name for this file" maxLength={80} defaultValue={fileName.replace(/\.csv$/i, "")} />
                <SelectField id="records-kind" name="kind" label="What it is" defaultValue="sportsbook_statement">
                  <option value="sportsbook_statement">A sportsbook statement</option>
                  <option value="tracker_csv">Another tracker&apos;s export</option>
                </SelectField>
                <Field id="records-start" name="period_start" type="date" label="First day it covers" required />
                <Field id="records-end" name="period_end" type="date" label="Last day it covers" required />
                <SelectField id="records-date-format" name="date_format" label="Date format" defaultValue="iso">
                  <option value="iso">2026-01-31</option>
                  <option value="us">1/31/2026</option>
                </SelectField>
                {columnSelect("records-col-date", "Date column", map.date, (v) => setMap({ ...map, date: v }))}
              </div>
              <fieldset className="space-y-3">
                <legend className="text-sm font-medium">Amounts</legend>
                <div className="flex flex-wrap gap-4 text-sm">
                  <label className="flex items-center gap-2"><input type="radio" name="amount" checked={map.amount === "profit"} onChange={() => setMap({ ...map, amount: "profit" })} /> One profit or net column</label>
                  <label className="flex items-center gap-2"><input type="radio" name="amount" checked={map.amount === "stake_payout"} onChange={() => setMap({ ...map, amount: "stake_payout" })} /> Stake and payout columns</label>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  {map.amount === "profit" ? (
                    columnSelect("records-col-profit", "Profit column", map.profit, (v) => setMap({ ...map, profit: v }))
                  ) : (
                    <>
                      {columnSelect("records-col-stake", "Stake column", map.stake, (v) => setMap({ ...map, stake: v }))}
                      {columnSelect("records-col-payout", "Payout column", map.payout, (v) => setMap({ ...map, payout: v }))}
                    </>
                  )}
                </div>
              </fieldset>
              <fieldset className="space-y-3">
                <legend className="text-sm font-medium">Sportsbook</legend>
                <div className="flex flex-wrap gap-4 text-sm">
                  <label className="flex items-center gap-2"><input type="radio" name="book-mode" checked={bookMode === "one"} onChange={() => setBookMode("one")} /> The whole file is one sportsbook</label>
                  <label className="flex items-center gap-2"><input type="radio" name="book-mode" checked={bookMode === "column"} onChange={() => setBookMode("column")} /> A column names the sportsbook</label>
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  {bookMode === "one" ? (
                    <Field id="records-book" name="sportsbook" label="Sportsbook, as in your tracker" list="records-books" maxLength={80} required hint="Use the same name as your tracker so the days line up." />
                  ) : (
                    columnSelect("records-col-book", "Sportsbook column", map.sportsbookColumn, (v) => setMap({ ...map, sportsbookColumn: v }))
                  )}
                  <datalist id="records-books">
                    {overview.tracker_sportsbooks.map((name) => (
                      <option key={name} value={name} />
                    ))}
                  </datalist>
                </div>
              </fieldset>
              <Button type="submit" disabled={busy}>{busy ? "Importing" : "Import"}</Button>
            </>
          ) : null}
        </form>
      ) : null}
      <div aria-live="polite">
        {result ? (
          <Notice tone={result.tone} role="status">
            {result.text}
            {result.problems.length ? (
              <ul className="mt-2 list-disc pl-5">
                {result.problems.map((problem) => (
                  <li key={problem}>{problem}</li>
                ))}
              </ul>
            ) : null}
          </Notice>
        ) : null}
      </div>
    </div>
  );
}
