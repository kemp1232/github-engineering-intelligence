import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router';
import { resolveRange, type DataRange, type DateRange } from './dateRange';

export function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

/** The global date range from the URL (`?from=&to=`), clamped to the snapshot's data range. */
export function useDateRange(dataRange: DataRange): DateRange | null {
  const [params] = useSearchParams();
  return resolveRange(params.get('from'), params.get('to'), dataRange);
}

/** Query string to carry the global filters (date range) across navigation. */
export function useFilterSearch(): string {
  const [params] = useSearchParams();
  const kept = new URLSearchParams();
  for (const name of ['from', 'to']) {
    const value = params.get(name);
    if (value !== null) kept.set(name, value);
  }
  const text = kept.toString();
  return text === '' ? '' : `?${text}`;
}
