// Date range handling. Dates are ISO calendar dates (YYYY-MM-DD) in UTC, like the datasets.
import type { CoverageStatus, CoverageSummary, ISODate } from '@/api/types';

export interface DateRange { from: ISODate; to: ISODate }
export interface DataRange { start: ISODate | null; end: ISODate | null }

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const DAY_MS = 86_400_000;
/** Upper bound on enumerated days (dashboard window is 90 days; this only guards bad input). */
const MAX_DAYS = 400;

export function isIsoDate(value: string | null | undefined): value is ISODate {
  if (value === null || value === undefined || !ISO_DATE.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

export function addDays(date: ISODate, days: number): ISODate {
  return new Date(new Date(`${date}T00:00:00Z`).getTime() + days * DAY_MS).toISOString().slice(0, 10);
}

export function daysBetween(from: ISODate, to: ISODate): number {
  return Math.round((new Date(`${to}T00:00:00Z`).getTime() - new Date(`${from}T00:00:00Z`).getTime()) / DAY_MS);
}

export function enumerateDates(range: DateRange): ISODate[] {
  const total = Math.min(daysBetween(range.from, range.to), MAX_DAYS);
  const dates: ISODate[] = [];
  for (let i = 0; i <= total; i += 1) dates.push(addDays(range.from, i));
  return dates;
}

/** Monday of the UTC week containing `date` (coverage weeks start on Monday). */
export function weekStartOf(date: ISODate): ISODate {
  const day = new Date(`${date}T00:00:00Z`).getUTCDay();
  return addDays(date, -((day + 6) % 7));
}

/**
 * Resolves `from`/`to` URL parameters against the snapshot's data range: invalid values fall back
 * to the data range, values outside it are clamped, and a reversed range is swapped.
 * Returns null when the snapshot has no data range.
 */
export function resolveRange(from: string | null, to: string | null, dataRange: DataRange): DateRange | null {
  const { start, end } = dataRange;
  if (!isIsoDate(start) || !isIsoDate(end)) return null;
  const clamp = (value: ISODate): ISODate => (value < start ? start : value > end ? end : value);
  let resolvedFrom = isIsoDate(from) ? clamp(from) : start;
  let resolvedTo = isIsoDate(to) ? clamp(to) : end;
  if (resolvedFrom > resolvedTo) [resolvedFrom, resolvedTo] = [resolvedTo, resolvedFrom];
  return { from: resolvedFrom, to: resolvedTo };
}

export interface RangePreset { label: string; days: number | null }
export const RANGE_PRESETS: readonly RangePreset[] = [
  { label: 'Last 7 days', days: 7 },
  { label: 'Last 14 days', days: 14 },
  { label: 'Last 30 days', days: 30 },
  { label: 'All data', days: null },
];

/** A preset ending at the latest data date, clamped to the data range. */
export function presetRange(preset: RangePreset, dataRange: DataRange): DateRange | null {
  if (!isIsoDate(dataRange.start) || !isIsoDate(dataRange.end)) return null;
  if (preset.days === null) return { from: dataRange.start, to: dataRange.end };
  const from = addDays(dataRange.end, -(preset.days - 1));
  return { from: from < dataRange.start ? dataRange.start : from, to: dataRange.end };
}

export function inRange(date: ISODate, range: DateRange): boolean {
  return date >= range.from && date <= range.to;
}

export function filterByRange<T extends { date: ISODate }>(rows: readonly T[], range: DateRange): T[] {
  return rows.filter((row) => inRange(row.date, range));
}

export function coverageStatusForDate(date: ISODate, coverage: CoverageSummary): CoverageStatus {
  const week = weekStartOf(date);
  return coverage.weeks.find((candidate) => candidate.week_start === week)?.status ?? 'missing';
}

export type SeriesPoint<K extends string> = { date: ISODate; coverage: CoverageStatus } & Record<K, number | null>;

/**
 * One point per calendar day of the range. A day with a row keeps its values. A day without a row
 * is 0 only when its week has complete verified coverage (a covered day with no events); otherwise
 * every value is null so charts draw a gap instead of a misleading zero.
 */
export function buildDailySeries<T extends { date: ISODate }, K extends keyof T & string>(
  rows: readonly T[], range: DateRange, coverage: CoverageSummary, keys: readonly K[],
): SeriesPoint<K>[] {
  const byDate = new Map(rows.map((row) => [row.date, row]));
  return enumerateDates(range).map((date) => {
    const row = byDate.get(date);
    const status = coverageStatusForDate(date, coverage);
    const point: Record<string, number | null | string> = { date, coverage: status };
    for (const key of keys) {
      const value = row?.[key];
      point[key] = row !== undefined ? (typeof value === 'number' ? value : null) : status === 'complete' ? 0 : null;
    }
    return point as SeriesPoint<K>;
  });
}

/** Sum of a numeric field over rows; null when there is no row at all (nothing observed). */
export function sumField<T>(rows: readonly T[], pick: (row: T) => number | null | undefined): number | null {
  let total = 0;
  let seen = false;
  for (const row of rows) {
    const value = pick(row);
    if (typeof value === 'number' && Number.isFinite(value)) {
      total += value;
      seen = true;
    }
  }
  return seen ? total : null;
}

/** Mean of a numeric field over rows; null when there is no row. */
export function meanField<T>(rows: readonly T[], pick: (row: T) => number | null | undefined): number | null {
  const total = sumField(rows, pick);
  const count = rows.filter((row) => typeof pick(row) === 'number').length;
  return total === null || count === 0 ? null : total / count;
}
