import { CalendarX } from 'lucide-react';
import type { CoverageStatus, CoverageSummary } from '@/api/types';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { COVERAGE_LABEL, incompleteWeeks } from '@/lib/coverage';
import type { DateRange } from '@/lib/dateRange';
import { formatDate, formatPercent } from '@/lib/format';

const VARIANT: Record<CoverageStatus, 'success' | 'warning' | 'muted'> = {
  complete: 'success',
  partial: 'warning',
  missing: 'muted',
};

export function CoverageBadge({ status, verifiedPct }: { status: CoverageStatus; verifiedPct?: number }) {
  const pct = status === 'partial' && verifiedPct !== undefined ? ` (${formatPercent(verifiedPct)})` : '';
  return (
    <Badge variant={VARIANT[status]} data-testid="coverage-badge" data-status={status}>
      {COVERAGE_LABEL[status]}{pct}
    </Badge>
  );
}

/**
 * Lists the weeks in the selected range without complete (168 h) verified coverage. Values in those
 * weeks are incomplete; week-over-week metrics for them are not reported.
 */
export function CoverageWarning({ coverage, range }: { coverage: CoverageSummary; range: DateRange | null }) {
  if (range === null) return null;
  const weeks = incompleteWeeks(range, coverage);
  if (weeks.length === 0) return null;
  return (
    <Alert variant="warning" data-testid="coverage-warning">
      <CalendarX aria-hidden />
      <AlertTitle>Incomplete coverage in the selected range</AlertTitle>
      <AlertDescription>
        <p>
          Some weeks have fewer than 168 verified hours of GH Archive data. Daily values in these weeks
          are shaded in charts and are lower bounds; gaps mean no data, not zero activity. Week-over-week
          metrics for these weeks are not reported.
        </p>
        <ul className="mt-2 flex flex-wrap gap-2">
          {weeks.map((week) => (
            <li key={week.week_start} className="flex items-center gap-1 text-xs">
              <span>Week of {formatDate(week.week_start)}:</span>
              <CoverageBadge status={week.status} verifiedPct={week.verified_pct} />
              <span className="text-muted-foreground">{week.verified_hours}/168 h</span>
            </li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}
