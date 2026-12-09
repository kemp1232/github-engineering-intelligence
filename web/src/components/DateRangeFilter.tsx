import { CalendarRange } from 'lucide-react';
import { useId } from 'react';
import { useSearchParams } from 'react-router';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { isIsoDate, presetRange, RANGE_PRESETS, resolveRange, type DataRange } from '@/lib/dateRange';

/** Global date range filter stored in the URL (`from`, `to`), clamped to the snapshot's data range. */
export function DateRangeFilter({ dataRange }: { dataRange: DataRange }) {
  const [params, setParams] = useSearchParams();
  const fromId = useId();
  const toId = useId();
  const range = resolveRange(params.get('from'), params.get('to'), dataRange);
  if (range === null) return null;

  const update = (from: string, to: string) => {
    const next = resolveRange(from, to, dataRange);
    if (next === null) return;
    setParams((previous) => {
      const merged = new URLSearchParams(previous);
      merged.set('from', next.from);
      merged.set('to', next.to);
      return merged;
    }, { replace: true });
  };

  return (
    <fieldset className="flex flex-wrap items-center gap-2" aria-label="Date range" data-testid="date-range-filter">
      <legend className="sr-only">Date range (UTC)</legend>
      <CalendarRange className="size-4 text-muted-foreground" aria-hidden />
      <label htmlFor={fromId} className="text-xs text-muted-foreground">From</label>
      <Input
        id={fromId}
        type="date"
        className="h-8 w-36"
        min={dataRange.start ?? undefined}
        max={range.to}
        value={range.from}
        onChange={(event) => { if (isIsoDate(event.target.value)) update(event.target.value, range.to); }}
      />
      <label htmlFor={toId} className="text-xs text-muted-foreground">To</label>
      <Input
        id={toId}
        type="date"
        className="h-8 w-36"
        min={range.from}
        max={dataRange.end ?? undefined}
        value={range.to}
        onChange={(event) => { if (isIsoDate(event.target.value)) update(range.from, event.target.value); }}
      />
      <div className="flex flex-wrap gap-1" role="group" aria-label="Range presets">
        {RANGE_PRESETS.map((preset) => {
          const target = presetRange(preset, dataRange);
          const active = target !== null && target.from === range.from && target.to === range.to;
          return (
            <Button
              key={preset.label}
              variant={active ? 'secondary' : 'ghost'}
              size="sm"
              aria-pressed={active}
              onClick={() => { if (target !== null) update(target.from, target.to); }}
            >
              {preset.label}
            </Button>
          );
        })}
      </div>
    </fieldset>
  );
}
