import { Info } from 'lucide-react';
import type { ReactNode } from 'react';
import type { CoverageSummary, MetricDefinition } from '@/api/types';
import { CoverageBadge } from '@/components/CoverageWarning';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { formatDate } from '@/lib/format';

export function PageHeader({ title, description, children }: { title: string; description: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
      <p className="max-w-3xl text-sm text-muted-foreground">{description}</p>
      {children}
    </div>
  );
}

export function Page({ children }: { children: ReactNode }) {
  return <div className="mx-auto flex w-full max-w-7xl flex-col gap-4">{children}</div>;
}

export function Section({ title, description, actions, children, testId }: {
  title: string; description?: ReactNode; actions?: ReactNode; children: ReactNode; testId?: string;
}) {
  return (
    <Card data-testid={testId} aria-label={title}>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-2">
        <div className="flex flex-col gap-1">
          <CardTitle><h2>{title}</h2></CardTitle>
          {description !== undefined && <CardDescription>{description}</CardDescription>}
        </div>
        {actions}
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

/** Notes shipped with the dataset (source limits, heuristics) plus page-specific caveats. */
export function DataNotes({ notes, extra = [] }: { notes: readonly string[]; extra?: readonly string[] }) {
  const all = [...extra, ...notes];
  if (all.length === 0) return null;
  return (
    <Card className="bg-muted/40" aria-label="About this data" data-testid="data-notes">
      <CardHeader className="flex-row items-center gap-2">
        <Info className="size-4 text-muted-foreground" aria-hidden />
        <CardTitle><h2>About this data</h2></CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="list-disc space-y-1 pl-5 text-xs text-muted-foreground">
          {all.map((note) => <li key={note}>{note}</li>)}
        </ul>
      </CardContent>
    </Card>
  );
}

export function describe(definitions: Record<string, MetricDefinition>, key: string, fallback?: string): string | undefined {
  return definitions[key]?.description ?? fallback;
}

/** Compact list of coverage weeks with their status badges. */
export function CoverageWeeks({ weeks }: { weeks: readonly { week_start: string; status: CoverageSummary['weeks'][number]['status']; verified_pct: number }[] }) {
  return (
    <ul className="flex flex-wrap gap-2" aria-label="Coverage by week">
      {weeks.map((week) => (
        <li key={week.week_start} className="flex items-center gap-1 text-xs">
          <span className="text-muted-foreground">{formatDate(week.week_start)}</span>
          <CoverageBadge status={week.status} verifiedPct={week.verified_pct} />
        </li>
      ))}
    </ul>
  );
}
