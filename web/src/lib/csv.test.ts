import { describe, expect, it } from 'vitest';
import { escapeCell, guardCell, safeFilename, toCsv } from './csv';

describe('guardCell (formula injection)', () => {
  it.each([
    ['=1+1', "'=1+1"],
    ['+cmd', "'+cmd"],
    ['-2+3', "'-2+3"],
    ['@SUM(A1)', "'@SUM(A1)"],
    ['\tTAB', "'\tTAB"],
    ['\rCR', "'\rCR"],
    ['=HYPERLINK("http://x","y")', '\'=HYPERLINK("http://x","y")'],
  ])('prefixes %j with a quote', (input, expected) => {
    expect(guardCell(input)).toBe(expected);
  });

  it('leaves safe text unchanged', () => {
    expect(guardCell('huggingface/transformers')).toBe('huggingface/transformers');
    expect(guardCell('a=b')).toBe('a=b');
    expect(guardCell('')).toBe('');
  });

  it('keeps numbers numeric, including negatives, and empties null and non-finite values', () => {
    expect(guardCell(-42.58)).toBe('-42.58');
    expect(guardCell(0)).toBe('0');
    expect(guardCell(null)).toBe('');
    expect(guardCell(undefined)).toBe('');
    expect(guardCell(Number.NaN)).toBe('');
    expect(guardCell(true)).toBe('true');
  });
});

describe('escapeCell (RFC 4180)', () => {
  it('quotes delimiters, quotes and line breaks', () => {
    expect(escapeCell('a,b')).toBe('"a,b"');
    expect(escapeCell('say "hi"')).toBe('"say ""hi"""');
    expect(escapeCell('line1\nline2')).toBe('"line1\nline2"');
  });

  it('guards before quoting so a quoted formula is still neutralized', () => {
    expect(escapeCell('=1,2')).toBe('"\'=1,2"');
    expect(escapeCell('\rx')).toBe('"\'\rx"');
  });
});

describe('toCsv', () => {
  it('writes a header and CRLF-terminated rows', () => {
    const csv = toCsv(
      [{ header: 'name', value: (r: { name: string; n: number | null }) => r.name }, { header: 'n', value: (r) => r.n }],
      [{ name: '=evil()', n: 1 }, { name: 'ok', n: null }],
    );
    expect(csv).toBe("name,n\r\n'=evil(),1\r\nok,\r\n");
  });
});

describe('safeFilename', () => {
  it('keeps only safe characters and forces .csv', () => {
    expect(safeFilename('overview_daily_2026-11-02_2026-11-17.csv')).toBe('overview_daily_2026-11-02_2026-11-17.csv');
    expect(safeFilename('../../etc/passwd')).toBe('etc_passwd.csv');
    expect(safeFilename('')).toBe('export.csv');
  });
});
