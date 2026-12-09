import { describe, expect, it } from 'vitest';
import type { CoverageSummary } from '@/api/types';
import { weeksInRange } from './coverage';
import { buildDailySeries, enumerateDates, isIsoDate, meanField, presetRange, RANGE_PRESETS, resolveRange, sumField, weekStartOf } from './dateRange';

const dataRange = { start: '2026-11-02', end: '2026-11-17' };
const coverage: CoverageSummary = {
  complete_weeks: 1,
  latest_complete_week: '2026-11-02',
  weeks: [
    { week_start: '2026-11-02', expected_hours: 168, ingested_hours: 168, transformed_hours: 168, verified_hours: 168, verified_pct: 100, status: 'complete' },
    { week_start: '2026-11-16', expected_hours: 168, ingested_hours: 36, transformed_hours: 36, verified_hours: 36, verified_pct: 21.43, status: 'partial' },
  ],
};

describe('isIsoDate', () => {
  it('accepts real calendar dates only', () => {
    expect(isIsoDate('2026-11-02')).toBe(true);
    expect(isIsoDate('2026-02-30')).toBe(false);
    expect(isIsoDate('2026-1-2')).toBe(false);
    expect(isIsoDate('<script>')).toBe(false);
    expect(isIsoDate(null)).toBe(false);
  });
});

describe('resolveRange', () => {
  it('defaults to the data range', () => {
    expect(resolveRange(null, null, dataRange)).toEqual({ from: '2026-11-02', to: '2026-11-17' });
  });
  it('clamps to the data range and swaps reversed bounds', () => {
    expect(resolveRange('2026-01-01', '2027-01-01', dataRange)).toEqual({ from: '2026-11-02', to: '2026-11-17' });
    expect(resolveRange('2026-11-10', '2026-11-05', dataRange)).toEqual({ from: '2026-11-05', to: '2026-11-10' });
  });
  it('ignores invalid values', () => {
    expect(resolveRange('garbage', '2026-11-09', dataRange)).toEqual({ from: '2026-11-02', to: '2026-11-09' });
  });
  it('returns null without a data range', () => {
    expect(resolveRange('2026-11-02', null, { start: null, end: null })).toBeNull();
  });
});

describe('presets and weeks', () => {
  it('ends presets at the latest data date and clamps the start', () => {
    expect(presetRange(RANGE_PRESETS[0] ?? { label: '', days: 7 }, dataRange)).toEqual({ from: '2026-11-11', to: '2026-11-17' });
    expect(presetRange({ label: '30', days: 30 }, dataRange)).toEqual({ from: '2026-11-02', to: '2026-11-17' });
  });
  it('finds Monday-start UTC weeks', () => {
    expect(weekStartOf('2026-11-02')).toBe('2026-11-02');
    expect(weekStartOf('2026-11-08')).toBe('2026-11-02');
    expect(weekStartOf('2026-11-17')).toBe('2026-11-16');
  });
  it('enumerates inclusive ranges', () => {
    expect(enumerateDates({ from: '2026-11-30', to: '2026-12-02' })).toEqual(['2026-11-30', '2026-12-01', '2026-12-02']);
  });
  it('reports weeks absent from coverage as missing', () => {
    const weeks = weeksInRange({ from: '2026-11-02', to: '2026-11-17' }, coverage);
    expect(weeks.map((w) => [w.week_start, w.status])).toEqual([
      ['2026-11-02', 'complete'], ['2026-11-09', 'missing'], ['2026-11-16', 'partial'],
    ]);
  });
});

describe('buildDailySeries', () => {
  const rows = [{ date: '2026-11-03', events: 5 }, { date: '2026-11-16', events: 7 }];
  const series = buildDailySeries(rows, { from: '2026-11-02', to: '2026-11-18' }, coverage, ['events'] as const);
  const byDate = Object.fromEntries(series.map((p) => [p.date, p.events]));

  it('keeps observed values', () => {
    expect(byDate['2026-11-03']).toBe(5);
    expect(byDate['2026-11-16']).toBe(7);
  });
  it('uses zero only for days without rows in fully covered weeks', () => {
    expect(byDate['2026-11-02']).toBe(0);
  });
  it('uses null (a gap) for days in missing or partial weeks, never zero', () => {
    expect(byDate['2026-11-10']).toBeNull();
    expect(byDate['2026-11-18']).toBeNull();
    expect(series.find((p) => p.date === '2026-11-18')?.coverage).toBe('partial');
  });
});

describe('aggregates', () => {
  it('returns null instead of zero when nothing was observed', () => {
    expect(sumField([], (r: { n: number }) => r.n)).toBeNull();
    expect(meanField([], (r: { n: number }) => r.n)).toBeNull();
    expect(sumField([{ n: 1 }, { n: 2 }], (r) => r.n)).toBe(3);
    expect(meanField([{ n: 1 }, { n: 2 }], (r) => r.n)).toBe(1.5);
  });
});
