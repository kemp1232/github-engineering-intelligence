import { useState } from 'react';
import { useDataset } from '@/api/queries';
import type { DashboardDatasetResponse, RepositoryHealthData } from '@/api/types';
import { BarChart } from '@/components/charts/BarChart';
import { CHART_COLORS } from '@/components/charts/TimeSeriesChart';
import { ALL_CATEGORIES, CategoryFilter } from '@/components/CategoryFilter';
import { DataTable } from '@/components/DataTable';
import { BOT_HEURISTIC_NOTE } from '@/components/labels';
import { CoverageWeeks, DataNotes, Page, PageHeader, Section } from '@/components/Page';
import { healthColumns } from '@/components/scoredColumns';
import { EmptyState, InsufficientCoverageState, QueryView } from '@/components/StateViews';
import { formatNumber, formatScore } from '@/lib/format';
import { useFilterSearch } from '@/lib/hooks';

export function HealthFormula({ data }: { data: RepositoryHealthData }) {
  const { weights, caps, thresholds } = data;
  const parts = [
    { name: 'merge_ratio', weight: weights.merge_ratio, text: 'min(PRs merged / PRs opened, 1)' },
    { name: 'review_intensity', weight: weights.review_intensity, text: `min(review events per opened PR / ${formatNumber(caps.review_intensity)}, 1)` },
    { name: 'issue_closure_ratio', weight: weights.issue_closure_ratio, text: 'min(issue closures / issues opened, 1)' },
    { name: 'contributor_breadth', weight: weights.contributor_breadth, text: `min(distinct qualifying contributors / ${formatNumber(caps.contributor_breadth)}, 1)` },
    { name: 'human_share', weight: weights.human_share, text: "share of events by actors not detected as bots ('[bot]' heuristic)" },
  ];
  return (
    <div className="flex flex-col gap-2 text-sm" data-testid="health-formula">
      <p className="font-mono text-xs">score = round(100 × Σ wᵢ·cᵢ / Σ wᵢ, 2), summed over components cᵢ that are not null</p>
      <ul className="grid grid-cols-1 gap-1 text-xs md:grid-cols-2">
        {parts.map((part) => (
          <li key={part.name}><span className="font-mono">w={formatNumber(part.weight)}</span> · <span className="font-medium">{part.name}</span> = {part.text}</li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        Computed over complete weeks only. A score is published only with ≥ {thresholds.min_complete_weeks} complete week(s), ≥ {formatNumber(thresholds.min_events)} events
        and ≥ {formatNumber(thresholds.min_prs_opened)} opened PRs; otherwise the status is “insufficient evidence” and the score is empty. Concentration,
        activity growth and active weeks are shown for context and are not part of the score.
      </p>
    </div>
  );
}

export function RepositoryHealthPage() {
  const query = useDataset('repository_health');
  return (
    <Page>
      <PageHeader
        title="Repository health"
        description="Descriptive indicators of how repositories handle pull requests, reviews and issues, combined into a transparent, configurable score."
      />
      <QueryView query={query} label="repository health">{(envelope) => <HealthContent envelope={envelope} />}</QueryView>
    </Page>
  );
}

function HealthContent({ envelope }: { envelope: DashboardDatasetResponse<'repository_health'> }) {
  const [category, setCategory] = useState(ALL_CATEGORIES);
  const search = useFilterSearch();
  const data = envelope.data;
  if (data.repositories.length === 0) {
    return <EmptyState title="No repositories scored" message="The published snapshot has no repository health rows yet." />;
  }
  const categories = [...new Set(data.repositories.map((r) => r.category))].sort();
  const rows = data.repositories.filter((r) => category === ALL_CATEGORIES || r.category === category);
  const scored = rows.filter((r) => r.status === 'ok' && r.score !== null);
  const completeWeeks = data.window.filter((w) => w.status === 'complete').length;

  return (
    <>
      <Section title="Evaluation window" description={`Last ${data.window_weeks} weeks; only complete weeks count.`}>
        <CoverageWeeks weeks={data.window} />
        {completeWeeks < data.thresholds.min_complete_weeks && (
          <div className="mt-3">
            <InsufficientCoverageState message={`Only ${completeWeeks} complete week(s) in the window; at least ${data.thresholds.min_complete_weeks} are needed for a score.`} />
          </div>
        )}
      </Section>
      <Section title="Score formula" description="Weights and caps come from config/analytics.yml (repository_health).">
        <HealthFormula data={data} />
      </Section>
      <div className="flex justify-end">
        <CategoryFilter categories={categories} value={category} onChange={setCategory} />
      </div>
      <Section title="Health scores" description={`${scored.length} of ${rows.length} repositories have sufficient evidence for a score.`}>
        {scored.length === 0
          ? <InsufficientCoverageState title="Insufficient evidence" message="No repository in this selection meets the sample and coverage thresholds." />
          : <BarChart title="Health score by repository" layout="vertical" categoryKey="repository" valueFormatter={formatScore} height={Math.max(160, scored.slice(0, 15).length * 28)}
            data={scored.slice(0, 15).map((r) => ({ repository: r.repository, score: r.score }))} series={[{ key: 'score', label: 'Health score', color: CHART_COLORS[1] }]} />}
      </Section>
      <Section title="Repositories" description="Sample sizes and reasons are shown for every row; insufficient evidence rows have no score.">
        <DataTable caption="Repository health" columns={healthColumns(search)} rows={rows} rowKey={(r) => String(r.repo_id)}
          initialSort={{ key: 'score', direction: 'desc' }} exportFilename="repository_health.csv" testId="repository-health-table" />
      </Section>
      <DataNotes notes={envelope.notes} extra={[BOT_HEURISTIC_NOTE]} />
    </>
  );
}
