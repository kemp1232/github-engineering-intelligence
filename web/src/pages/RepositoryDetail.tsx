import { Link, useParams } from 'react-router';
import { ApiClientError } from '@/api/client';
import { parseRepoId, useRepository } from '@/api/queries';
import type { RepositoryDetailResponse, TopContributor } from '@/api/types';
import { CHART_COLORS, TimeSeriesChart } from '@/components/charts/TimeSeriesChart';
import { CoverageWarning } from '@/components/CoverageWarning';
import { DataTable, type Column } from '@/components/DataTable';
import { BOT_HEURISTIC_NOTE, EvidenceBadge } from '@/components/labels';
import { MetricCard, MetricGrid } from '@/components/MetricCard';
import { Page, PageHeader, Section } from '@/components/Page';
import { EmptyState, ErrorState, InsufficientCoverageState, LoadingState } from '@/components/StateViews';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { buildDailySeries, filterByRange, sumField } from '@/lib/dateRange';
import { formatDuration, formatNumber, formatRatio, formatScore, formatShare } from '@/lib/format';
import { useDateRange } from '@/lib/hooks';
import { WEEK_COLUMNS } from './Contributors';

const TOP_COLUMNS: readonly Column<TopContributor>[] = [
  { key: 'actor', header: 'Contributor', cell: (r) => r.actor, sortValue: (r) => r.actor },
  { key: 'qualifying_contribution_events', header: 'Contributions', cell: (r) => formatNumber(r.qualifying_contribution_events), sortValue: (r) => r.qualifying_contribution_events, align: 'right' },
  { key: 'active_days', header: 'Active days', cell: (r) => formatNumber(r.active_days), sortValue: (r) => r.active_days, align: 'right' },
];

export function RepositoryDetailPage() {
  const { id } = useParams();
  const repoId = parseRepoId(id);
  const query = useRepository(repoId);

  if (repoId === null) {
    return (
      <Page>
        <PageHeader title="Repository not found" description="The repository id in the address is not valid." />
        <div><Button asChild variant="outline"><Link to="/">Go to the overview</Link></Button></div>
      </Page>
    );
  }
  return (
    <Page>
      {query.isPending && <LoadingState label="repository" />}
      {query.isError && (query.error instanceof ApiClientError && query.error.code === 'not_found' ? (
        <>
          <PageHeader title="Repository not indexed" description={`Repository ${String(repoId)} is not in the current snapshot's bounded repository index (top repositories by activity).`} />
          <EmptyState title="No detail available" message="Search for another repository with the search box above." />
        </>
      ) : <ErrorState error={query.error} onRetry={() => void query.refetch()} />)}
      {query.isSuccess && <RepositoryContent response={query.data} />}
    </Page>
  );
}

function RepositoryContent({ response }: { response: RepositoryDetailResponse }) {
  const range = useDateRange(response.data_range);
  const repo = response.data;
  const rows = range === null ? [] : filterByRange(repo.daily, range);
  const series = range === null ? [] : buildDailySeries(repo.daily, range, response.coverage, ['total_events', 'active_human_actors', 'prs_opened', 'prs_merged', 'stars'] as const);
  const sampleText = `${rows.length} active days in range`;
  const health = repo.health;
  const prMeasured = repo.pr_summary.merged;
  const issuesClosed = repo.issue_summary.closed;

  return (
    <>
      <PageHeader title={repo.repository} description={`Observed public activity for this repository. Owner: ${repo.owner ?? 'unknown'}.`}>
        <div className="flex flex-wrap gap-2"><Badge variant="secondary">{repo.category}</Badge><Badge variant="outline">id {repo.repo_id}</Badge></div>
      </PageHeader>
      <CoverageWarning coverage={response.coverage} range={range} />
      <MetricGrid>
        <MetricCard label="Observed events" value={sumField(rows, (r) => r.total_events)} sample={sampleText} definition="Observed public events in the selected range. Days without events in fully covered weeks count as zero." />
        <MetricCard label="Observed star acquisition" value={sumField(rows, (r) => r.stars)} sample={sampleText} definition="WatchEvent 'started' events observed in the range; a proxy for interest, not adoption." />
        <MetricCard label="Time to merge (median)" value={repo.pr_summary.merge_p50_seconds} format={formatDuration} nullReason="No merge with an observed opening."
          sample={`Observed PRs: ${formatNumber(prMeasured)} merged, ${formatNumber(repo.pr_summary.closed)} closed, ${formatNumber(repo.pr_summary.open_observed)} open`}
          definition="Median seconds from the earliest observed 'opened' to the earliest 'merged' event, whole snapshot window." />
        <MetricCard label="Issue resolution (median)" value={repo.issue_summary.resolution_p50_seconds} format={formatDuration} nullReason="No closure with an observed creation."
          sample={`Observed issues: ${formatNumber(issuesClosed)} closed, ${formatNumber(repo.issue_summary.open_observed)} open`}
          definition="Median seconds from issue creation to the latest observed closure, whole snapshot window." />
      </MetricGrid>
      <Section title="Daily activity" description="Gaps mean no data; zero is shown only for days in fully covered weeks.">
        {rows.length === 0 && series.every((p) => p.total_events === null)
          ? <InsufficientCoverageState message="No verified data for this repository in the selected range." />
          : <TimeSeriesChart title="Repository daily activity" data={series} series={[
            { key: 'total_events', label: 'Events', color: CHART_COLORS[0] },
            { key: 'active_human_actors', label: 'Non-bot actors', color: CHART_COLORS[1] },
            { key: 'prs_opened', label: 'PRs opened', color: CHART_COLORS[2] },
            { key: 'prs_merged', label: 'PRs merged', color: CHART_COLORS[3] },
          ]} />}
      </Section>
      <Section title="Health" description="Same formula as the Repository Health dashboard.">
        {health === null ? <EmptyState title="Not scored" message="This repository is not in the health ranking." /> : (
          <div className="flex flex-col gap-2 text-sm" data-testid="repository-health">
            <div className="flex items-center gap-2">
              <EvidenceBadge status={health.status} />
              <span>Health score: <span className="font-semibold" data-testid="health-score">{formatScore(health.score)}</span></span>
            </div>
            <p className="text-xs text-muted-foreground">
              Merge ratio {formatRatio(health.components.merge_ratio)} · review intensity {formatRatio(health.components.review_intensity)} ·
              issue closure {formatRatio(health.components.issue_closure_ratio)} · contributor breadth {formatNumber(health.components.contributor_breadth)} ·
              non-bot share {formatShare(health.components.human_share)} · concentration {formatShare(health.components.top_contributor_share)}
            </p>
            <p className="text-xs text-muted-foreground">
              Sample: {health.sample.complete_weeks} complete weeks, {formatNumber(health.sample.events)} events, {formatNumber(health.sample.prs_opened)} PRs, {formatNumber(health.sample.issues_opened)} issues.
              {health.reasons.length > 0 && ` Not scored because: ${health.reasons.join('; ')}.`}
            </p>
          </div>
        )}
      </Section>
      <Section title="Weekly contributors and retention" description="Retention is reported only when both weeks have complete coverage.">
        <DataTable caption="Weekly retention" columns={WEEK_COLUMNS} rows={repo.weekly_retention} rowKey={(r) => r.week_start}
          initialSort={{ key: 'week_start', direction: 'asc' }} exportFilename={`repository_${String(repo.repo_id)}_weekly.csv`} testId="repository-weekly-table" />
      </Section>
      <Section title="Top contributors" description={BOT_HEURISTIC_NOTE}>
        <DataTable caption="Top contributors" columns={TOP_COLUMNS} rows={repo.top_contributors} rowKey={(r) => String(r.actor_id)}
          initialSort={{ key: 'qualifying_contribution_events', direction: 'desc' }} exportFilename={`repository_${String(repo.repo_id)}_contributors.csv`} testId="repository-contributors-table" />
      </Section>
    </>
  );
}
