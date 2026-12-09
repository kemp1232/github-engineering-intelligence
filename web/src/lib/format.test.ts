import { describe, expect, it } from 'vitest';
import { formatAge, formatBytes, formatDate, formatDuration, formatNumber, formatPercent, formatScore, formatShare, NOT_AVAILABLE } from './format';

describe('format helpers', () => {
  it('never renders missing values as zero', () => {
    for (const fn of [formatNumber, formatPercent, formatShare, formatScore, formatDuration, formatBytes]) {
      expect(fn(null)).toBe(NOT_AVAILABLE);
      expect(fn(undefined)).toBe(NOT_AVAILABLE);
      expect(fn(Number.NaN)).toBe(NOT_AVAILABLE);
    }
    expect(formatDate(null)).toBe(NOT_AVAILABLE);
  });

  it('formats numbers, percentages and shares', () => {
    expect(formatNumber(12345)).toBe('12,345');
    expect(formatNumber(1.234)).toBe('1.23');
    expect(formatPercent(21.43)).toBe('21.4%');
    expect(formatPercent(10, true)).toBe('+10.0%');
    expect(formatPercent(-42.58, true)).toBe('-42.6%');
    expect(formatShare(0.91)).toBe('91.0%');
    expect(formatScore(72.7)).toBe('72.7');
  });

  it('formats durations with the two largest units', () => {
    expect(formatDuration(30)).toBe('< 1m');
    expect(formatDuration(45 * 60)).toBe('45m');
    expect(formatDuration(3 * 3600 + 12 * 60)).toBe('3h 12m');
    expect(formatDuration(111_249)).toBe('1d 6h');
    expect(formatDuration(-5)).toBe(NOT_AVAILABLE);
  });

  it('formats bytes, dates and ages', () => {
    expect(formatBytes(394_811)).toBe('395 KB');
    expect(formatBytes(9_500_000_000)).toBe('9.5 GB');
    expect(formatDate('2026-11-02')).toBe('Nov 2, 2026');
    expect(formatAge('2026-12-01T00:00:00Z', Date.parse('2026-12-01T03:00:00Z'))).toBe('3h ago');
  });
});
