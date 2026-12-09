import { useDataset } from '@/api/queries';
import type { DashboardDatasetResponse, DurationSummary, PrIssueDay } from '@/api/types';
import { BarChart } from '@/components/charts/BarChart';
import { CHART_COLORS, TimeSeriesChart } from '@/components/charts/TimeSeriesChart';
import { CoverageWarning } from '@/components/CoverageWarning';
import { DataTable, type Column } from '@/components/DataTable';
import { MetricCard, MetricGrid } from '@/components/MetricCard';
import { DataNotes, describe, Page, PageHeader, Section } from '@/components/Page';
import { EmptyState, InsufficientCoverageState, QueryView } from '@/components/StateViews';
import { buildDailySeries, filterByRange, sumField } from '@/lib/dateRange';
import { formatDate, formatDuration, formatNumber } from '@/lib/format';
import { useDateRange } from '@/lib/hooks';

const DAY_COLUMNS: readonly Column<PrIssueDay>[] = [
  { key: 'date', header: 'Date', cell: (r) => formatDate(r.date), sortValue: (r) => r.date },
  { key: 'prs_opened', header: 'PRs opened', cell: (r) => formatNumber(r.prs_opened), sortValue: (r) => r.prs_opened, align: 'right' },
  { key: 'prs_merged', header: 'PRs merged', cell: (r) => formatNumber(r.prs_merged), sortValue: (r) => r.prs_merged, align: 'right' },
  { key: 'pr_closed_events', header: 'PR closures', cell: (r) => formatNumber(r.pr_closed_events), sortValue: (r) => r.pr_closed_events, align: 'right' },
  { key: 'pr_reopened_events', header: 'PR reopens', cell: (r) => formatNumber(r.pr_reopened_events), sortValue: (r) => r.pr_reopened_events, align: 'right' },
  { key: 'pr_review_events', header: 'Review events', cell: (r) => formatNumber(r.pr_review_events), sortValue: (r) => r.pr_review_events, align: 'right' },
  { key: 'issues_opened', header: 'Issues opened', cell: (r) => formatNumber(r.issues_opened), sortValue: (r) => r.issues_opened, align: 'right' },
  { key: 'issue_closure_events', header: 'Issue closures', cell: (r) => formatNumber(r.issue_closure_events), sortValue: (r) => r.issue_closure_events, align: 'right' },
  { key: 'issue_reopened_events', header: 'Issue reopens', cell: (r) => formatNumber(r.issue_reopened_events), sortValue: (r) => r.issue_reopened_events, align: 'right' },
  { key: 'issue_comments', header: 'Issue comments', cell: (r) => formatNumber(r.issue_comments), sortValue: (r) => r.issue_comments, align: 'right' },
];

/** "n = 331 measurable; not measurable: merge not observed 246" */
export function durationSample(summary: DurationSummary): string {
  const excluded = Object.entries(summary.not_measurable)
    .filter(([, count]) => count > 0)
    .map(([reason, count]) => `${reason.replace(/_/g, ' ')} ${formatNumber(count)}`);
  return `n = ${formatNumber(summary.measurable)} measurable${excluded.length > 0 ? `; not measurable: ${excluded.join(', ')}` : ''}`;
}

function DurationSection({ title, description, summary }: { title: string; description: string | undefined; summary: DurationSummary }) {
  return (
    <Section title={title} description={description}>
      {summary.measurable === 0 ? (
        <InsufficientCoverageState title="Not measurable" message={`No item had both lifecycle events observed. ${durationSample(summary)}.`} />
      ) : (
        <BarChart
          title={`${title} distribution`}
          categoryKey="label"
          data={summary.buckets.map((bucket) => ({ label: bucket.label, count: bucket.count }))}
          series={[{ key: 'count', label: 'Items', color: CHART_COLORS[0] }]}
        />
      )}
      <p className="mt-2 text-xs text-muted-foreground">{durationSample(summary)}</p>
    </Section>
  );
}

export function PullRequestsIssuesPage() {
  const query = useDataset('pull_requests_issues');
  return (
    <Page>
      <PageHeader
        title="Pull requests & issues"
        description="Lifecycle events observed in GH Archive. Status and durations come from observed events only; they are not the authoritative current state on GitHub."
      />
      <QueryView query={query} label="pull requests and issues">{(envelope) => <PrIssueContent envelope={envelope} />}</QueryView>
    </Page>
  );
}

function PrIssueContent({ envelope }: { envelope: DashboardDatasetResponse<'pull_requests_issues'> }) {
  const range = useDateRange(envelope.data_range);
  const data = envelope.data;
  if (range === null || data.daily.length === 0) {
    return <EmptyState title="No pull request or issue data" message="The published snapshot has no lifecycle events yet." />;
  }
  const defs = envelope.definitions;
  const rows = filterByRange(data.daily, range);
  const series = buildDailySeries(data.daily, range, envelope.coverage,
    ['prs_opened', 'prs_merged', 'pr_review_events', 'issues_opened', 'issue_closure_events', 'issue_comments'] as const);
  const sampleText = `${rows.length} days with data in range`;
  const merge = data.pr_merge_duration;
  const resolution = data.issue_resolution_duration;
  const status = [
    { status: 'Merged', prs: data.pr_status.merged, issues: null },
    { status: 'Closed', prs: data.pr_status.closed, issues: data.issue_status.closed },
    { status: 'Open (observed)', prs: data.pr_status.open_observed, issues: data.issue_status.open_observed },
    { status: 'Unknown', prs: data.pr_status.unknown, issues: data.issue_status.unknown },
  ];

  return (
    <>
      <CoverageWarning coverage={envelope.coverage} range={range} />
      <MetricGrid>
        <MetricCard label="PRs opened" value={sumField(rows, (r) => r.prs_opened)} sample={sampleText} definition="PullRequestEvent with action 'opened'." />
        <MetricCard label="PRs merged" value={sumField(rows, (r) => r.prs_merged)} sample={sampleText} definition={describe(defs, 'prs_merged')} />
        <MetricCard label="Time to merge (median)" value={merge.p50_seconds} format={formatDuration} definition={describe(defs, 'pr_merge_duration')}
          sample={`${durationSample(merge)}; p90 ${formatDuration(merge.p90_seconds)}`} nullReason="No merge with an observed opening." />
        <MetricCard label="Issue resolution (median)" value={resolution.p50_seconds} format={formatDuration} definition={describe(defs, 'issue_resolution_duration')}
          sample={`${durationSample(resolution)}; p90 ${formatDuration(resolution.p90_seconds)}`} nullReason="No closure with an observed creation." />
      </MetricGrid>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Section title="Daily pull request activity" description="Gaps mean no data, not zero.">
          {rows.length === 0 ? <InsufficientCoverageState message="No verified data falls in the selected date range." /> : (
            <TimeSeriesChart title="Daily pull request activity" data={series} series={[
              { key: 'prs_opened', label: 'Opened', color: CHART_COLORS[0] },
              { key: 'prs_merged', label: 'Merged', color: CHART_COLORS[1] },
              { key: 'pr_review_events', label: 'Review events', color: CHART_COLORS[3] },
            ]} />
          )}
        </Section>
        <Section title="Daily issue activity" description="Gaps mean no data, not zero.">
          {rows.length === 0 ? <InsufficientCoverageState message="No verified data falls in the selected date range." /> : (
            <TimeSeriesChart title="Daily issue activity" data={series} series={[
              { key: 'issues_opened', label: 'Opened', color: CHART_COLORS[2] },
              { key: 'issue_closure_events', label: 'Closures', color: CHART_COLORS[1] },
              { key: 'issue_comments', label: 'Comments', color: CHART_COLORS[6] },
            ]} />
          )}
        </Section>
        <Section title="Observed status" description={`${describe(defs, 'pr_status') ?? ''} Whole snapshot window.`}>
          <BarChart title="Observed PR and issue status" categoryKey="status" data={status} series={[
            { key: 'prs', label: 'Pull requests', color: CHART_COLORS[0] },
            { key: 'issues', label: 'Issues', color: CHART_COLORS[2] },
          ]} />
        </Section>
        <DurationSection title="Time to merge" description={describe(defs, 'pr_merge_duration')} summary={merge} />
        <DurationSection title="Issue resolution time" description={describe(defs, 'issue_resolution_duration')} summary={resolution} />
      </div>
      <Section title="Daily lifecycle events" description="Days with data in the selected range.">
        <DataTable caption="Daily pull request and issue events" columns={DAY_COLUMNS} rows={rows} rowKey={(r) => r.date}
          initialSort={{ key: 'date', direction: 'desc' }} exportFilename={`pull_requests_issues_daily_${range.from}_${range.to}.csv`} testId="pr-issue-daily-table" />
      </Section>
      <DataNotes notes={envelope.notes} />
    </>
  );
}
