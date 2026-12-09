import { useDataset, usePipelineRuns } from '@/api/queries';
import type { DashboardDatasetResponse, PipelineRun, WeekCoverage } from '@/api/types';
import { CoverageBadge } from '@/components/CoverageWarning';
import { DataTable, type Column } from '@/components/DataTable';
import { MetricCard, MetricGrid } from '@/components/MetricCard';
import { DataNotes, describe, Page, PageHeader, Section } from '@/components/Page';
import { EmptyState, QueryView } from '@/components/StateViews';
import { Badge } from '@/components/ui/badge';
import { formatBytes, formatDate, formatDateTime, formatDuration, formatNumber, formatPercent } from '@/lib/format';

const COVERAGE_COLUMNS: readonly Column<WeekCoverage>[] = [
  { key: 'week_start', header: 'Week of', cell: (r) => formatDate(r.week_start), sortValue: (r) => r.week_start },
  { key: 'status', header: 'Status', cell: (r) => <CoverageBadge status={r.status} verifiedPct={r.verified_pct} />, sortValue: (r) => r.status },
  { key: 'ingested_hours', header: 'Ingested h', cell: (r) => formatNumber(r.ingested_hours), sortValue: (r) => r.ingested_hours, align: 'right' },
  { key: 'transformed_hours', header: 'Transformed h', cell: (r) => formatNumber(r.transformed_hours), sortValue: (r) => r.transformed_hours, align: 'right' },
  { key: 'verified_hours', header: 'Verified h', cell: (r) => `${formatNumber(r.verified_hours)} / ${r.expected_hours}`, sortValue: (r) => r.verified_hours, align: 'right' },
  { key: 'verified_pct', header: 'Verified', cell: (r) => formatPercent(r.verified_pct), sortValue: (r) => r.verified_pct, align: 'right' },
];

const RUN_STATUS_VARIANT: Record<string, 'success' | 'warning' | 'danger' | 'muted'> = {
  succeeded: 'success', no_op: 'muted', stopped_budget: 'warning', failed: 'danger', running: 'muted',
};

function runDuration(run: PipelineRun): number | null {
  if (run.finished_at === null) return null;
  const seconds = (new Date(run.finished_at).getTime() - new Date(run.started_at).getTime()) / 1000;
  return Number.isFinite(seconds) && seconds >= 0 ? seconds : null;
}

const RUN_COLUMNS: readonly Column<PipelineRun>[] = [
  { key: 'started_at', header: 'Started', cell: (r) => formatDateTime(r.started_at), sortValue: (r) => r.started_at },
  { key: 'trigger', header: 'Trigger', cell: (r) => r.trigger, sortValue: (r) => r.trigger },
  { key: 'status', header: 'Status', cell: (r) => <Badge variant={RUN_STATUS_VARIANT[r.status] ?? 'muted'}>{r.status.replace(/_/g, ' ')}</Badge>, sortValue: (r) => r.status },
  { key: 'duration', header: 'Duration', cell: (r) => formatDuration(runDuration(r)), sortValue: (r) => runDuration(r), align: 'right' },
  { key: 'stats', header: 'Stats', cell: (r) => (
    <span className="font-mono text-xs text-muted-foreground">
      {Object.entries(r.stats).map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : String(v)}`).join(' ') || '—'}
    </span>
  ), csv: (r) => JSON.stringify(r.stats) },
  { key: 'error', header: 'Error', cell: (r) => <span className="text-xs text-red-800">{r.error ?? '—'}</span>, csv: (r) => r.error },
  { key: 'run_id', header: 'Run', cell: (r) => <span className="font-mono text-xs">{r.run_id}</span>, sortValue: (r) => r.run_id },
];

export function PipelinePage() {
  const query = useDataset('pipeline');
  return (
    <Page>
      <PageHeader
        title="Pipeline & data quality"
        description="State of the published snapshot (storage, quality checks, coverage, budgets) and the most recent pipeline runs."
      />
      <QueryView query={query} label="pipeline">{(envelope) => <PipelineContent envelope={envelope} />}</QueryView>
      <RecentRuns />
    </Page>
  );
}

function PipelineContent({ envelope }: { envelope: DashboardDatasetResponse<'pipeline'> }) {
  const { snapshot, layers, quality, budgets, dbt, archives } = envelope.data;
  const defs = envelope.definitions;
  const budgetPct = budgets.r2_hard_bytes > 0 ? (budgets.r2_bytes_used / budgets.r2_hard_bytes) * 100 : null;
  const budgetVariant = budgets.level === 'ok' ? 'success' : budgets.level === 'warn' ? 'warning' : 'danger';
  const reasons = Object.entries(quality.by_reason).map(([reason, count]) => ({ reason, count }));

  return (
    <>
      <Section title="Published snapshot" testId="pipeline-snapshot">
        <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm md:grid-cols-2">
          <div><dt className="text-xs text-muted-foreground">Version</dt><dd className="font-mono text-xs">{snapshot.version_id}</dd></div>
          <div><dt className="text-xs text-muted-foreground">Created</dt><dd>{formatDateTime(snapshot.created_at)}</dd></div>
          <div><dt className="text-xs text-muted-foreground">Refresh strategy</dt><dd>{snapshot.strategy.replace(/_/g, ' ')}</dd></div>
          <div><dt className="text-xs text-muted-foreground">Model fingerprint</dt><dd className="font-mono text-xs" title={snapshot.model_fingerprint}>{snapshot.model_fingerprint.slice(0, 16)}…</dd></div>
          <div className="md:col-span-2"><dt className="text-xs text-muted-foreground">Affected dates ({snapshot.affected_dates.length})</dt>
            <dd className="text-xs">{snapshot.affected_dates.length === 0 ? 'none' : `${formatDate(snapshot.affected_dates[0])} – ${formatDate(snapshot.affected_dates[snapshot.affected_dates.length - 1])}`}</dd></div>
        </dl>
      </Section>
      <MetricGrid>
        <MetricCard label="Raw rows" value={quality.raw} definition="Event rows read from bronze archives." />
        <MetricCard label="Valid rows" value={quality.valid} definition="Rows that passed the Silver quality rules and deduplication." />
        <MetricCard label="Quarantined" value={quality.quarantined} definition={describe(defs, 'quarantined')} />
        <MetricCard label="Duplicates" value={quality.duplicates} definition={describe(defs, 'duplicates')} />
      </MetricGrid>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Section title="Quarantine reasons" description="First matching rule per rejected row.">
          {reasons.length === 0 ? <EmptyState title="No quarantined rows" message="Every row passed the quality rules." /> : (
            <DataTable caption="Quarantine reasons" columns={[
              { key: 'reason', header: 'Reason', cell: (r) => r.reason, sortValue: (r) => r.reason },
              { key: 'count', header: 'Rows', cell: (r) => formatNumber(r.count), sortValue: (r) => r.count, align: 'right' },
            ]} rows={reasons} rowKey={(r) => r.reason} initialSort={{ key: 'count', direction: 'desc' }} />
          )}
        </Section>
        <Section title="Checks and archives">
          <dl className="grid grid-cols-2 gap-2 text-sm">
            <div><dt className="text-xs text-muted-foreground">dbt tests passed</dt><dd>{formatNumber(dbt.passed)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">dbt tests failed / warned</dt><dd>{formatNumber(dbt.failed)} / {formatNumber(dbt.warned)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Archives ingested</dt><dd>{formatNumber(archives.success)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Archives missing (404)</dt><dd>{formatNumber(archives.missing)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Archives failed</dt><dd>{formatNumber(archives.failed)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Archives processing</dt><dd>{formatNumber(archives.processing)}</dd></div>
          </dl>
        </Section>
        <Section title="Storage" description="Object counts and bytes per layer at snapshot time.">
          <dl className="grid grid-cols-3 gap-2 text-sm">
            {(['bronze', 'silver', 'gold'] as const).map((layer) => (
              <div key={layer}>
                <dt className="text-xs capitalize text-muted-foreground">{layer}</dt>
                <dd>{formatBytes(layers[layer].bytes)}</dd>
                <dd className="text-xs text-muted-foreground">{formatNumber(layers[layer].objects)} objects</dd>
              </div>
            ))}
          </dl>
        </Section>
        <Section title="Storage budget" description="R2 free tier is 10 GB; the pipeline stops before the hard limit.">
          <div className="flex flex-col gap-2 text-sm">
            <div className="flex items-center gap-2">
              <Badge variant={budgetVariant} data-testid="budget-level">{budgets.level.replace('_', ' ')}</Badge>
              <span>{formatBytes(budgets.r2_bytes_used)} used of {formatBytes(budgets.r2_hard_bytes)} hard limit ({formatPercent(budgetPct)})</span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded bg-muted" role="meter" aria-label="Storage budget used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={budgetPct ?? 0}>
              <div className="h-full bg-primary" style={{ width: `${Math.min(100, budgetPct ?? 0)}%` }} />
            </div>
            <p className="text-xs text-muted-foreground">Warning at {formatBytes(budgets.r2_warn_bytes)}.</p>
          </div>
        </Section>
      </div>
      <Section title="Coverage by week" description="168 expected hours per Monday-start UTC week. Only verified hours count as coverage.">
        <DataTable caption="Coverage by week" columns={COVERAGE_COLUMNS} rows={envelope.coverage.weeks} rowKey={(r) => r.week_start}
          initialSort={{ key: 'week_start', direction: 'desc' }} exportFilename="pipeline_coverage_weeks.csv" testId="pipeline-coverage-table" />
      </Section>
      <DataNotes notes={envelope.notes} />
    </>
  );
}

function RecentRuns() {
  const runs = usePipelineRuns(20);
  return (
    <Section title="Recent pipeline runs" description="Live from the metadata database (not part of the snapshot)." testId="pipeline-runs">
      <QueryView query={runs} label="pipeline runs">
        {(data) => (
          <DataTable caption="Recent pipeline runs" columns={RUN_COLUMNS} rows={data.runs} rowKey={(r) => r.run_id}
            initialSort={{ key: 'started_at', direction: 'desc' }} exportFilename="pipeline_runs.csv"
            emptyTitle="No runs recorded" emptyMessage="The pipeline has not recorded any run yet." testId="pipeline-runs-table" />
        )}
      </QueryView>
    </Section>
  );
}
