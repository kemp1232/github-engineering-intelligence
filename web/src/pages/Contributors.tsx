import { useDataset } from '@/api/queries';
import type { ContributorWeek, DashboardDatasetResponse, TopContributor } from '@/api/types';
import { CHART_COLORS, TimeSeriesChart } from '@/components/charts/TimeSeriesChart';
import { CoverageBadge, CoverageWarning } from '@/components/CoverageWarning';
import { DataTable, type Column } from '@/components/DataTable';
import { BOT_HEURISTIC_NOTE, NEWLY_OBSERVED_NOTE, REPORTING_STATUS_LABEL, ReportingStatusBadge } from '@/components/labels';
import { MetricCard, MetricGrid } from '@/components/MetricCard';
import { DataNotes, describe, Page, PageHeader, Section } from '@/components/Page';
import { EmptyState, InsufficientCoverageState, QueryView } from '@/components/StateViews';
import { addDays, buildDailySeries, filterByRange, meanField, sumField } from '@/lib/dateRange';
import { formatDate, formatNumber, formatPercent } from '@/lib/format';
import { useDateRange } from '@/lib/hooks';

export const WEEK_COLUMNS: readonly Column<ContributorWeek>[] = [
  { key: 'week_start', header: 'Week of', cell: (r) => formatDate(r.week_start), sortValue: (r) => r.week_start },
  { key: 'coverage_status', header: 'Coverage', cell: (r) => <CoverageBadge status={r.coverage_status} />, sortValue: (r) => r.coverage_status },
  { key: 'active_contributors', header: 'Contributors', cell: (r) => formatNumber(r.active_contributors), sortValue: (r) => r.active_contributors, align: 'right' },
  { key: 'previous_contributors', header: 'Previous week', cell: (r) => formatNumber(r.previous_contributors), sortValue: (r) => r.previous_contributors, align: 'right' },
  { key: 'retained_contributors', header: 'Retained', cell: (r) => formatNumber(r.retained_contributors), sortValue: (r) => r.retained_contributors, align: 'right' },
  { key: 'retention_pct', header: 'Retention', cell: (r) => formatPercent(r.retention_pct), sortValue: (r) => r.retention_pct, align: 'right',
    description: 'Null unless this week and the previous week both have complete (168 h) coverage.' },
  { key: 'growth_pct', header: 'Growth', cell: (r) => formatPercent(r.growth_pct, true), sortValue: (r) => r.growth_pct, align: 'right' },
  { key: 'reporting_status', header: 'Status', cell: (r) => <ReportingStatusBadge status={r.reporting_status} />, csv: (r) => REPORTING_STATUS_LABEL[r.reporting_status] },
];

const TOP_COLUMNS: readonly Column<TopContributor>[] = [
  { key: 'actor', header: 'Contributor', cell: (r) => r.actor, sortValue: (r) => r.actor },
  { key: 'qualifying_contribution_events', header: 'Contributions', cell: (r) => formatNumber(r.qualifying_contribution_events), sortValue: (r) => r.qualifying_contribution_events, align: 'right' },
  { key: 'active_days', header: 'Active days', cell: (r) => formatNumber(r.active_days), sortValue: (r) => r.active_days, align: 'right' },
  { key: 'repositories', header: 'Repositories', cell: (r) => formatNumber(r.repositories), sortValue: (r) => r.repositories, align: 'right' },
];

/** The latest week whose retention and growth are reportable (both weeks fully covered). */
export function latestEligibleWeek(weeks: readonly ContributorWeek[]): ContributorWeek | null {
  const eligible = weeks.filter((week) => week.reporting_status === 'coverage_eligible');
  return eligible.reduce<ContributorWeek | null>((latest, week) => (latest === null || week.week_start > latest.week_start ? week : latest), null);
}

export function ContributorsPage() {
  const query = useDataset('contributors');
  return (
    <Page>
      <PageHeader
        title="Contributors"
        description="Qualifying contributors are distinct non-bot actors with a contribution event (push, pull request, review, issue, comment or release). Retention and growth are reported only for fully covered weeks."
      />
      <QueryView query={query} label="contributors">{(envelope) => <ContributorsContent envelope={envelope} />}</QueryView>
    </Page>
  );
}

function ContributorsContent({ envelope }: { envelope: DashboardDatasetResponse<'contributors'> }) {
  const range = useDateRange(envelope.data_range);
  const { daily, weekly, top } = envelope.data;
  if (range === null || (daily.length === 0 && weekly.length === 0)) {
    return <EmptyState title="No contributor data" message="The published snapshot has no contributor activity yet." />;
  }
  const defs = envelope.definitions;
  const rows = filterByRange(daily, range);
  const weeks = weekly.filter((week) => week.week_start <= range.to && addDays(week.week_start, 6) >= range.from);
  const latest = latestEligibleWeek(weeks);
  const series = buildDailySeries(daily, range, envelope.coverage, ['qualifying_contributors', 'bot_actors', 'qualifying_contribution_events'] as const);
  const sampleText = `${rows.length} days with data in range`;
  const notEligible = 'Needs this week and the previous week with complete (168 h) coverage.';

  return (
    <>
      <CoverageWarning coverage={envelope.coverage} range={range} />
      <MetricGrid>
        <MetricCard
          label="Avg daily qualifying contributors"
          value={meanField(rows, (r) => r.qualifying_contributors)}
          format={(v) => formatNumber(v === null ? null : Math.round(v))}
          definition={describe(defs, 'qualifying_contributors')}
          sample={sampleText}
        />
        <MetricCard label="Qualifying contribution events" value={sumField(rows, (r) => r.qualifying_contribution_events)} sample={sampleText}
          definition="Contribution events by non-bot actors in the selected range." />
        <MetricCard
          label="Weekly retention"
          value={latest?.retention_pct ?? null}
          format={formatPercent}
          definition={describe(defs, 'retention_pct')}
          nullReason={notEligible}
          sample={latest === null ? undefined : `Week of ${formatDate(latest.week_start)}; n = ${formatNumber(latest.previous_contributors)} previous-week contributors`}
          status={latest === null ? <ReportingStatusBadge status="insufficient_coverage" /> : undefined}
        />
        <MetricCard
          label="Weekly contributor growth"
          value={latest?.growth_pct ?? null}
          format={(v) => formatPercent(v, true)}
          definition={describe(defs, 'growth_pct')}
          nullReason={notEligible}
          sample={latest === null ? undefined : `Week of ${formatDate(latest.week_start)}; ${formatNumber(latest.active_contributors)} vs ${formatNumber(latest.previous_contributors)}`}
        />
      </MetricGrid>
      <Section title="Daily contributors" description="Qualifying (non-bot) contributors and detected bot actors per day. Gaps mean no data, not zero.">
        {rows.length === 0
          ? <InsufficientCoverageState message="No verified data falls in the selected date range." />
          : <TimeSeriesChart title="Daily contributors" data={series} series={[
            { key: 'qualifying_contributors', label: 'Qualifying contributors', color: CHART_COLORS[0] },
            { key: 'bot_actors', label: 'Bot actors (heuristic)', color: CHART_COLORS[6] },
          ]} />}
      </Section>
      <Section title="Weekly contributors and retention" description="Monday-start UTC weeks overlapping the selected range. Retention and growth are null unless both weeks have complete coverage.">
        {weeks.length > 0 && latestEligibleWeek(weeks) === null && (
          <div className="mb-3">
            <InsufficientCoverageState message="No week in this range has two consecutive fully covered weeks, so retention and growth are not reported." />
          </div>
        )}
        <DataTable caption="Weekly contributors and retention" columns={WEEK_COLUMNS} rows={weeks} rowKey={(r) => r.week_start}
          initialSort={{ key: 'week_start', direction: 'asc' }} exportFilename={`contributors_weekly_${range.from}_${range.to}.csv`} testId="contributors-weekly-table" />
      </Section>
      <Section title="Most active contributors" description="Whole snapshot window, by qualifying contribution events (bots excluded by the heuristic).">
        <DataTable caption="Most active contributors" columns={TOP_COLUMNS} rows={top} rowKey={(r) => String(r.actor_id)}
          initialSort={{ key: 'qualifying_contribution_events', direction: 'desc' }} exportFilename="contributors_top.csv" testId="contributors-top-table" />
      </Section>
      <DataNotes notes={envelope.notes} extra={[NEWLY_OBSERVED_NOTE, BOT_HEURISTIC_NOTE]} />
    </>
  );
}
