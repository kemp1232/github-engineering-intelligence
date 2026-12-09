// RFC 4180 CSV with a spreadsheet formula-injection guard (OWASP "CSV injection").

export type CsvValue = string | number | boolean | null | undefined;

export interface CsvColumn<T> {
  header: string;
  value: (row: T) => CsvValue;
}

/** Leading characters that spreadsheet applications interpret as the start of a formula. */
const FORMULA_TRIGGERS = new Set(['=', '+', '-', '@', '\t', '\r']);

/**
 * Text cells starting with = + - @ TAB or CR are prefixed with a single quote so spreadsheets
 * treat them as text. Finite numbers are typed values, not text, and are written as numbers
 * (a negative growth such as -42.5 stays numeric). Booleans become true/false, null/undefined
 * and non-finite numbers become an empty cell.
 */
export function guardCell(value: CsvValue): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : '';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  const first = value.charAt(0);
  return FORMULA_TRIGGERS.has(first) ? `'${value}` : value;
}

/** Quotes a guarded cell when it contains a delimiter, quote or line break (RFC 4180). */
export function escapeCell(value: CsvValue): string {
  const text = guardCell(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function toCsv<T>(columns: readonly CsvColumn<T>[], rows: readonly T[]): string {
  const lines = [columns.map((column) => escapeCell(column.header)).join(',')];
  for (const row of rows) lines.push(columns.map((column) => escapeCell(column.value(row))).join(','));
  return `${lines.join('\r\n')}\r\n`;
}

/** File names are built from fixed labels and ISO dates only; anything else is replaced. */
export function safeFilename(name: string): string {
  const cleaned = name.replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^[._]+/, '').slice(0, 120);
  return cleaned.endsWith('.csv') ? cleaned : `${cleaned || 'export'}.csv`;
}

export function downloadCsv(filename: string, csv: string): void {
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = safeFilename(filename);
  anchor.rel = 'noopener';
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // Revoke after the click has been dispatched; the download keeps its own reference.
  setTimeout(() => URL.revokeObjectURL(url), 1_000);
}
