/**
 * Bet tags (F15): splitting an `oddvex-bets-csv-1` file into the parts the API takes, one
 * request each. Pure, so it is tested without a browser (`csv-records.test.ts`).
 *
 * A record ends at a line break outside quotes (CRLF as OddVex writes, or LF as some editors
 * save); a line break inside a quoted note stays in its record. Each part repeats the header
 * and carries `first_row`, the file row of its first record, so a problem the API reports is
 * numbered as in the user's file. No value is read or changed here: the server parses the CSV.
 */

export const BOM = "﻿";
/** The API's cap on data rows in one part (`limits.MAX_IMPORT_ROWS`). */
export const MAX_ROWS_PER_PART = 500;

export type CsvPart = { csv: string; firstRow: number; rows: number };

/** The file's records as written, each with its own line break, without a leading BOM. */
export function splitRecords(text: string): string[] {
  const body = text.startsWith(BOM) ? text.slice(BOM.length) : text;
  const records: string[] = [];
  let start = 0;
  let quoted = false;
  for (let i = 0; i < body.length; i += 1) {
    const char = body[i];
    if (char === '"') quoted = !quoted;
    else if (!quoted && char === "\n") {
      records.push(body.slice(start, i + 1));
      start = i + 1;
    }
  }
  if (start < body.length) records.push(body.slice(start));
  return records.filter((record) => record.replace(/\r?\n$/, "") !== "");
}

/** The size of the request body that carries `csv`, in UTF-8 bytes. */
export function bodyBytes(csv: string, firstRow: number): number {
  return envelopeBytes(firstRow) + textBytes(csv);
}

const encoder = new TextEncoder();

/** The bytes `text` adds inside a JSON string, escapes included. Additive over records that end in a line break. */
function textBytes(text: string): number {
  return encoder.encode(JSON.stringify(text)).length - 2;
}

/** The bytes of `{"csv":"","first_row":N}`. */
function envelopeBytes(firstRow: number): number {
  return encoder.encode(JSON.stringify({ csv: "", first_row: firstRow })).length;
}

export class CsvTooLarge extends Error {
  constructor(public row: number) {
    super(`Row ${row} is too large to send. Shorten its notes and try again.`);
  }
}

/**
 * The parts to send in turn: the header, then as many records as fit in `maxBytes` (the
 * API's `limits.import_body_bytes`) and {@link MAX_ROWS_PER_PART}. Throws {@link CsvTooLarge}
 * for a record that cannot fit even alone. A file with only a header gives no part.
 */
export function csvParts(text: string, maxBytes: number): CsvPart[] {
  const records = splitRecords(text);
  if (records.length === 0) return [];
  const header = records[0].endsWith("\n") ? records[0] : `${records[0]}\r\n`;
  const parts: CsvPart[] = [];
  // Each record is measured once and the part's size kept as a running count: JSON escapes
  // character by character, so the escaped size of joined records is the sum of theirs.
  const headerBytes = textBytes(header);
  let current: string[] = [];
  let currentBytes = 0;
  let firstRow = 2;
  const flush = () => {
    if (current.length) parts.push({ csv: header + current.join(""), firstRow, rows: current.length });
    firstRow += current.length;
    current = [];
    currentBytes = 0;
  };
  for (let index = 1; index < records.length; index += 1) {
    const record = records[index].endsWith("\n") ? records[index] : `${records[index]}\r\n`;
    const row = index + 1;
    const bytes = textBytes(record);
    if (envelopeBytes(row) + headerBytes + bytes > maxBytes) throw new CsvTooLarge(row);
    if (current.length >= MAX_ROWS_PER_PART || envelopeBytes(firstRow) + headerBytes + currentBytes + bytes > maxBytes) flush();
    current.push(record);
    currentBytes += bytes;
  }
  flush();
  return parts;
}

/** The name the export is saved under: `oddvex-bets-YYYY-MM-DD.csv` (the reader's day, UTC). */
export function exportFileName(now: Date): string {
  return `oddvex-bets-${now.toISOString().slice(0, 10)}.csv`;
}
