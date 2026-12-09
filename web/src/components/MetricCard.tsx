import { Info } from 'lucide-react';
import type { ReactNode } from 'react';
import { Card } from '@/components/ui/card';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { formatNumber, NOT_AVAILABLE } from '@/lib/format';

export interface MetricCardProps {
  label: string;
  /** Raw number (formatted with `format`) or null when not measurable / not covered. */
  value: number | null;
  format?: (value: number | null) => string;
  /** Definition shown in the tooltip (from the dataset's `definitions` or a fixed text). */
  definition?: string | undefined;
  /** Sample size / coverage line under the value, e.g. "n = 331 measurable". */
  sample?: ReactNode;
  /** Badge such as a coverage or evidence status. */
  status?: ReactNode;
  /** Shown instead of a bare dash when value is null. */
  nullReason?: string;
}

export function MetricCard({ label, value, format = formatNumber, definition, sample, status, nullReason }: MetricCardProps) {
  const text = value === null ? NOT_AVAILABLE : format(value);
  return (
    <Card className="flex flex-col gap-1 p-4" data-testid="metric-card" aria-label={label}>
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-xs font-medium text-muted-foreground">{label}</h3>
        {definition !== undefined && (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                className="rounded-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                aria-label={`Definition of ${label}`}
              >
                <Info className="size-3.5" aria-hidden />
              </button>
            </TooltipTrigger>
            <TooltipContent>{definition}</TooltipContent>
          </Tooltip>
        )}
      </div>
      <p className="text-2xl font-semibold tabular-nums" data-testid="metric-value">
        {text}
      </p>
      {value === null && nullReason !== undefined && <p className="text-xs text-muted-foreground">{nullReason}</p>}
      {status}
      {sample !== undefined && <p className="text-xs text-muted-foreground">{sample}</p>}
    </Card>
  );
}

export function MetricGrid({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">{children}</div>;
}
