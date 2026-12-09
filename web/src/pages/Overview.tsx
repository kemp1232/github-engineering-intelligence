import { useDataset } from '@/api/queries';
import type { DashboardDatasetResponse, OverviewDay } from '@/api/types';
import { BarChart } from '@/components/charts/BarChart';
import { CHART_COLORS, TimeSeriesChart } from '@/components/charts/TimeSeriesChart';
import { CoverageWarning } from '@/components/CoverageWarning';
import { DataTable, type Column } from '@/components/DataTable';
import { MetricCard, MetricGrid } from '@/components/MetricCard';
import { DataNotes, describe, Page, PageHeader, Section } from '@/components/Page';
import { EmptyState, InsufficientCoverageState, QueryView } from '@/components/StateViews';
import { buildDailySeries, filterByRange, meanField, sumField } from '@/lib/dateRange';
import { formatDate, formatNumber } from '@/lib/format';
import { useDateRange } from '@/lib/hooks';

const DAY_COLUMNS: readonly Column<OverviewDay>[] = [
  { key: 'date', header: 'Date', cell: (r) => formatDate(r.date), sortValue: (r) => r.date },
  { key: 'total_events', header: 'Events', cell: (r) => formatNumber(r.total_events), sortValue: (r) => r.total_events, align: 'right' },
  { key: 'active_repositories', header: 'Active repos', cell: (r) => formatNumber(r.active_repositories), sortValue: (r) => r.active_repositories, align: 'right' },
  { key: 'active_actors', header: 'Active actors', cell: (r) => formatNumber(r.active_actors), sortValue: (r) => r.active_actors, align: 'right' },
  { key: 'active_human_actors', header: 'Non-bot actors', cell: (r) => formatNumber(r.active_human_actors), sortValue: (r) => r.active_human_actors, align: 'right' },
  { key: 'bot_events', header: 'Bot events', cell: (r) => formatNumber(r.bot_events), sortValue: (r) => r.bot_events, align: 'right' },
  { key: 'prs_opened', header: 'PRs opened', cell: (r) => formatNumber(r.prs_opened), sortValue: (r) => r.prs_opened, align: 'right' },
  { key: 'prs_merged', header: 'PRs merged', cell: (r) => formatNumber(r.prs_merged), sortValue: (r) => r.prs_merged, align: 'right' },
  { key: 'issues_opened', header: 'Issues opened', cell: (r) => formatNumber(r.issues_opened), sortValue: (r) => r.issues_opened, align: 'right' },
  { key: 'issues_closed', header: 'Issue closures', cell: (r) => formatNumber(r.issues_closed), sortValue: (r) => r.issues_closed, align: 'right' },
  { key: 'stars', header: 'Observed stars', cell: (r) => formatNumber(r.stars), sortValue: (r) => r.stars, align: 'right' },
  { key: 'forks', header: 'Forks', cell: (r) => formatNumber(r.forks), sortValue: (r) => r.forks, align: 'right' },
  { key: 'releases', header: 'Releases', cell: (r) => formatNumber(r.releases), sortValue: (r) => r.releases, align: 'right' },
];

export function OverviewPage() {
  const query = useDataset('overview');
  return (
    <Page>
      <PageHeader
        title="Overview"
        description="Observed public GitHub activity from GH Archive for the selected date range: events, actors, pull requests, issues and observed star acquisition."
      />
      <QueryView query={query} label="overview">{(envelope) => <OverviewContent envelope={envelope} />}</QueryView>
    </Page>
  );
}

function OverviewContent({ envelope }: { envelope: DashboardDatasetResponse<'overview'> }) {
  const range = useDateRange(envelope.data_range);
  const { daily, event_types: eventTypes } = envelope.data;
  if (range === null || daily.length === 0) {
    return <EmptyState title="No data in this snapshot" message="The published snapshot has no daily activity yet." />;
  }
  const rows = filterByRange(daily, range);
  const defs = envelope.definitions;
  const sampleText = `${rows.length} of ${daily.length} days with data in range`;
  const series = buildDailySeries(daily, range, envelope.coverage, [
    'total_events', 'bot_events', 'active_actors', 'active_human_actors', 'prs_opened', 'prs_merged', 'issues_opened', 'issues_closed', 'stars',
  ] as const);

  return (
    <>
      <CoverageWarning coverage={envelope.coverage} range={range} />
      {rows.length === 0 ? (
        <InsufficientCoverageState message="No verified data falls in the selected date range. Choose a range inside the snapshot's data range." />
      ) : (
        <>
          <MetricGrid>
            <MetricCard label="Observed events" value={sumField(rows, (r) => r.total_events)} definition={describe(defs, 'total_events')} sample={sampleText} />
            <MetricCard label="PRs opened" value={sumField(rows, (r) => r.prs_opened)} definition={describe(defs, 'prs_opened')} sample={sampleText} />
            <MetricCard label="PRs merged" value={sumField(rows, (r) => r.prs_merged)} definition={describe(defs, 'prs_merged')} sample={sampleText} />
            <MetricCard label="Issues opened" value={sumField(rows, (r) => r.issues_opened)} definition={describe(defs, 'issues_opened')} sample={sampleText} />
            <MetricCard label="Issue closures" value={sumField(rows, (r) => r.issues_closed)} definition={describe(defs, 'issues_closed')} sample={sampleText} />
            <MetricCard label="Observed star acquisition" value={sumField(rows, (r) => r.stars)} definition={describe(defs, 'stars')} sample={sampleText} />
            <MetricCard label="Forks" value={sumField(rows, (r) => r.forks)} definition={describe(defs, 'forks')} sample={sampleText} />
            <MetricCard
              label="Avg daily non-bot actors"
              value={meanField(rows, (r) => r.active_human_actors)}
              format={(v) => formatNumber(v === null ? null : Math.round(v))}
              definition={`${describe(defs, 'active_human_actors') ?? ''} Averaged over days with data; distinct actors are not additive across days. Bot detection is a heuristic ('[bot]' login suffix).`}
              sample={sampleText}
            />
          </MetricGrid>
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <Section title="Daily events" description="Total and bot events per day (UTC). Gaps mean no data, not zero.">
              <TimeSeriesChart title="Daily events" data={series} series={[
                { key: 'total_events', label: 'Events', color: CHART_COLORS[0] },
                { key: 'bot_events', label: 'Bot events (heuristic)', color: CHART_COLORS[6] },
              ]} />
            </Section>
            <Section title="Daily active actors" description="Distinct actors per day; non-bot means not detected by the '[bot]' heuristic.">
              <TimeSeriesChart title="Daily active actors" data={series} series={[
                { key: 'active_actors', label: 'Active actors', color: CHART_COLORS[0] },
                { key: 'active_human_actors', label: 'Non-bot actors', color: CHART_COLORS[1] },
              ]} />
            </Section>
            <Section title="Pull request and issue flow" description="Opened, merged and closed events per day.">
              <TimeSeriesChart title="Pull request and issue flow" data={series} series={[
                { key: 'prs_opened', label: 'PRs opened', color: CHART_COLORS[0] },
                { key: 'prs_merged', label: 'PRs merged', color: CHART_COLORS[1] },
                { key: 'issues_opened', label: 'Issues opened', color: CHART_COLORS[2] },
                { key: 'issues_closed', label: 'Issue closures', color: CHART_COLORS[3] },
              ]} />
            </Section>
            <Section title="Event types" description="Whole snapshot window (not filtered by the date range).">
              {eventTypes.length === 0
                ? <EmptyState title="No event types" message="No events were observed in the snapshot window." />
                : <BarChart title="Events by type" layout="vertical" categoryKey="event_type" data={eventTypes} series={[{ key: 'events', label: 'Events', color: CHART_COLORS[0] }]} />}
            </Section>
          </div>
          <Section title="Daily activity" description="Days with data in the selected range.">
            <DataTable
              caption="Daily activity"
              columns={DAY_COLUMNS}
              rows={rows}
              rowKey={(r) => r.date}
              initialSort={{ key: 'date', direction: 'desc' }}
              exportFilename={`overview_daily_${range.from}_${range.to}.csv`}
              testId="overview-daily-table"
            />
          </Section>
        </>
      )}
      <DataNotes notes={envelope.notes} />
    </>
  );
}
