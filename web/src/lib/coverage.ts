import type { CoverageStatus, CoverageSummary, ISODate, WeekCoverage } from '@/api/types';
import { addDays, weekStartOf, type DateRange } from './dateRange';

export interface RangeWeek {
  week_start: ISODate;
  status: CoverageStatus;
  verified_hours: number;
  verified_pct: number;
}

/**
 * Coverage weeks overlapping the range. Weeks absent from the snapshot's coverage list have no
 * verified hours and are reported as 'missing' (never silently skipped).
 */
export function weeksInRange(range: DateRange, coverage: CoverageSummary): RangeWeek[] {
  const known = new Map<ISODate, WeekCoverage>(coverage.weeks.map((week) => [week.week_start, week]));
  const weeks: RangeWeek[] = [];
  for (let week = weekStartOf(range.from); week <= range.to; week = addDays(week, 7)) {
    const entry = known.get(week);
    weeks.push(entry === undefined
      ? { week_start: week, status: 'missing', verified_hours: 0, verified_pct: 0 }
      : { week_start: week, status: entry.status, verified_hours: entry.verified_hours, verified_pct: entry.verified_pct });
  }
  return weeks;
}

export function incompleteWeeks(range: DateRange, coverage: CoverageSummary): RangeWeek[] {
  return weeksInRange(range, coverage).filter((week) => week.status !== 'complete');
}

export const COVERAGE_LABEL: Record<CoverageStatus, string> = {
  complete: 'Complete coverage',
  partial: 'Partial coverage',
  missing: 'No coverage',
};
