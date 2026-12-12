import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it, vi } from "vitest";
import { bodyBytes, BOM, CsvTooLarge, csvParts, exportFileName, MAX_ROWS_PER_PART, splitRecords } from "./csv-records";

const GOLDEN = readFileSync(path.resolve(__dirname, "../../../../data/fixtures/bet_tags/csv_expected.csv"), "utf8");
const HEADER = "bet_id,notes\r\n";

describe("splitRecords", () => {
  it("splits at line breaks outside quotes and keeps each record as written", () => {
    const text = `${BOM}${HEADER}a,"one, ""two""\nthree"\r\nb,plain\r\nc,"line\r\nbreak"\nd,last`;
    expect(splitRecords(text)).toEqual([HEADER, 'a,"one, ""two""\nthree"\r\n', "b,plain\r\n", 'c,"line\r\nbreak"\n', "d,last"]);
  });

  it("drops blank lines and the BOM", () => {
    expect(splitRecords(`${BOM}${HEADER}\r\nb,x\r\n\r\n`)).toEqual([HEADER, "b,x\r\n"]);
    expect(splitRecords("")).toEqual([]);
  });

  it("reads the golden export as 21 bets, a note with a line break in one record", () => {
    const records = splitRecords(GOLDEN);
    expect(records).toHaveLength(22);
    expect(records.every((record) => record.endsWith("\r\n"))).toBe(true);
    expect(records.some((record) => record.slice(0, -2).includes("\n"))).toBe(true);
    expect(records.join("")).toBe(GOLDEN.slice(BOM.length));
  });
});

describe("csvParts", () => {
  it("repeats the header, numbers each part's first row as in the file and keeps every byte", () => {
    const records = splitRecords(GOLDEN);
    const limit = bodyBytes(records[0], 2) + 1500; // the header and a few rows
    const parts = csvParts(GOLDEN, limit);
    expect(parts.length).toBeGreaterThan(1);
    let row = 2;
    for (const part of parts) {
      expect(part.csv.startsWith(records[0])).toBe(true);
      expect(part.firstRow).toBe(row);
      expect(bodyBytes(part.csv, part.firstRow)).toBeLessThanOrEqual(limit);
      row += part.rows;
    }
    expect(row).toBe(23);
    expect(parts.map((part) => part.csv.slice(records[0].length)).join("")).toBe(records.slice(1).join(""));
  });

  it("sends everything in one part when it fits, and nothing for a header alone", () => {
    expect(csvParts(GOLDEN, 1_000_000)).toHaveLength(1);
    expect(csvParts(HEADER, 1_000)).toEqual([]);
  });

  it("caps the rows of a part and adds a line break to a last record without one", () => {
    const text = HEADER + Array.from({ length: MAX_ROWS_PER_PART + 2 }, (_, n) => `r${n},x`).join("\r\n");
    const parts = csvParts(text, 10_000_000);
    expect(parts.map((part) => [part.firstRow, part.rows])).toEqual([[2, MAX_ROWS_PER_PART], [MAX_ROWS_PER_PART + 2, 2]]);
    expect(parts[1].csv.endsWith("\r\n")).toBe(true);
  });

  it("refuses a row that cannot fit even alone, naming its file row", () => {
    const text = `${HEADER}a,short\r\nb,${"x".repeat(500)}\r\n`;
    expect(() => csvParts(text, 300)).toThrow(CsvTooLarge);
    try {
      csvParts(text, 300);
    } catch (error) {
      expect((error as CsvTooLarge).row).toBe(3);
    }
  });

  it("splits as measuring every whole part would, encoding each record only a few times", () => {
    // The reference: measure the whole candidate part for every record (quadratic).
    function reference(text: string, maxBytes: number) {
      const records = splitRecords(text);
      const header = records[0];
      const parts: { csv: string; firstRow: number; rows: number }[] = [];
      let current: string[] = [];
      let firstRow = 2;
      for (let index = 1; index < records.length; index += 1) {
        const record = records[index].endsWith("\n") ? records[index] : `${records[index]}\r\n`;
        if (current.length >= MAX_ROWS_PER_PART || bodyBytes(header + current.join("") + record, firstRow) > maxBytes) {
          parts.push({ csv: header + current.join(""), firstRow, rows: current.length });
          firstRow += current.length;
          current = [];
        }
        current.push(record);
      }
      parts.push({ csv: header + current.join(""), firstRow, rows: current.length });
      return parts;
    }
    const cells = ["plain", '"quoted ""x"", y"', '"line\nbreak"', "é€😀", '"tab\tand\u0001control"', "\\back"];
    const text = HEADER + Array.from({ length: 1200 }, (_, n) => `r${n},${cells[n % cells.length]}${"x".repeat(n % 37)}\r\n`).join("");
    for (const limit of [300, 1_000, 4_096, 64_512]) expect(csvParts(text, limit)).toEqual(reference(text, limit));

    const encode = vi.spyOn(TextEncoder.prototype, "encode");
    csvParts(text, 64_512);
    const encoded = encode.mock.calls.reduce((sum, [input]) => sum + (input ?? "").length, 0);
    encode.mockRestore();
    expect(encoded).toBeLessThan(4 * text.length);
  });

  it("measures the body in UTF-8 bytes, as the API's limit does", () => {
    expect(bodyBytes("é", 2)).toBe(new TextEncoder().encode('{"csv":"é","first_row":2}').length);
    expect(bodyBytes("é", 2)).toBe(26);
  });
});

it("names the saved file by its day", () => {
  expect(exportFileName(new Date("2026-12-06T23:59:00Z"))).toBe("oddvex-bets-2026-12-06.csv");
});
