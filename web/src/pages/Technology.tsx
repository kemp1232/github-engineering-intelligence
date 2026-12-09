import { useState } from 'react';
import { useDataset } from '@/api/queries';
import type { CoverageSummary, DashboardDatasetResponse, ISODate, MomentumSignal, TechnologyCategory, TechnologyDay } from '@/api/types';
import { BarChart } from '@/components/charts/BarChart';
import { chartColor, CHART_COLORS, TimeSeriesChart } from '@/components/charts/TimeSeriesChart';
import { ALL_CATEGORIES, CategoryFilter } from '@/components/CategoryFilter';
import { CoverageWarning } from '@/components/CoverageWarning';
import { DataTable, type Column } from '@/components/DataTable';
import { ENGAGEMENT_NOTE } from '@/components/labels';
import { momentumColumns } from '@/components/momentumColumns';
import { DataNotes, Page, PageHeader, Section } from '@/components/Page';
import { EmptyState, InsufficientCoverageState, QueryView } from '@/components/StateViews';
import { buildDailySeries, type DateRange } from '@/lib/dateRange';
import { formatNumber, formatPercent } from '@/lib/format';
import { useDateRange, useFilterSearch } from '@/lib/hooks';

const MAX_CHART_CATEGORIES = 6;

const CATEGORY_COLUMNS: readonly Column<TechnologyCategory>[] = [
  { key: 'category', header: 'Category', cell: (r) => r.category, sortValue: (r) => r.category },
  { key: 'repositories', header: 'Repositories', cell: (r) => formatNumber(r.repositories), sortValue: (r) => r.repositories, align: 'right' },
  { key: 'events', header: 'Events', cell: (r) => formatNumber(r.events), sortValue: (r) => r.events, align: 'right' },
  { key: 'contributors', header: 'Contributors', cell: (r) => formatNumber(r.contributors), sortValue: (r) => r.contributors, align: 'right' },
  { key: 'share_pct', header: 'Share of events', cell: (r) => formatPercent(r.share_pct), sortValue: (r) => r.share_pct, align: 'right' },
];

/**
 * Pivots per-category daily rows into one row per date. On a date that has rows, a category without
 * a row had no events (0); dates without any row are left to buildDailySeries' coverage rule.
 */
export function pivotCategoryDaily(daily: readonly TechnologyDay[], categories: readonly string[], range: DateRange, coverage: CoverageSummary) {
  const byDate = new Map<ISODate, PivotRow>();
  for (const row of daily) {
    let entry = byDate.get(row.date);
    if (entry === undefined) {
      entry = { date: row.date };
      for (const name of categories) entry[name] = 0;
      byDate.set(row.date, entry);
    }
    if (categories.includes(row.category)) entry[row.category] = row.events;
  }
  return buildDailySeries([...byDate.values()], range, coverage, categories);
}

interface PivotRow { date: ISODate; [category: string]: number | string }

export function TechnologyPage() {
  const query = useDataset('technology');
  return (
    <Page>
      <PageHeader
        title="Emerging technology"
        description="Activity grouped into technology categories by explicit repository and organization name rules, and descriptive momentum signals over complete weeks."
      />
      <QueryView query={query} label="technology">{(envelope) => <TechnologyContent envelope={envelope} />}</QueryView>
    </Page>
  );
}

function TechnologyContent({ envelope }: { envelope: DashboardDatasetResponse<'technology'> }) {
  const range = useDateRange(envelope.data_range);
  const search = useFilterSearch();
  const [category, setCategory] = useState(ALL_CATEGORIES);
  const data = envelope.data;
  if (range === null || data.categories.length === 0) {
    return <EmptyState title="No technology data" message="The published snapshot has no categorized activity yet." />;
  }
  const allCategories = data.categories.map((c) => c.category);
  const chartCategories = category === ALL_CATEGORIES ? allCategories.slice(0, MAX_CHART_CATEGORIES) : [category];
  const series = pivotCategoryDaily(data.daily, chartCategories, range, envelope.coverage);
  const hasRows = data.daily.some((row) => row.date >= range.from && row.date <= range.to);
  const matches = <T extends { category: string }>(row: T) => category === ALL_CATEGORIES || row.category === category;
  const columns = momentumColumns<MomentumSignal>(search);

  return (
    <>
      <CoverageWarning coverage={envelope.coverage} range={range} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-muted-foreground">Rules version {data.rules_version}; unmatched repositories are labelled “{data.unclassified_label}”.</p>
        <CategoryFilter categories={allCategories} value={category} onChange={setCategory} />
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Section title="Daily events by category" description={category === ALL_CATEGORIES ? `Top ${Math.min(MAX_CHART_CATEGORIES, allCategories.length)} categories by events. Gaps mean no data, not zero.` : 'Gaps mean no data, not zero.'}>
          {!hasRows ? <InsufficientCoverageState message="No verified data falls in the selected date range." /> : (
            <TimeSeriesChart title="Daily events by category" data={series} series={chartCategories.map((c, i) => ({ key: c, label: c, color: chartColor(i) }))} />
          )}
        </Section>
        <Section title="Share of events" description="Whole snapshot window.">
          <BarChart title="Share of events by category" layout="vertical" categoryKey="category" valueFormatter={(v) => formatPercent(v)}
            data={data.categories.filter(matches).map((c) => ({ category: c.category, share_pct: c.share_pct }))}
            series={[{ key: 'share_pct', label: 'Share of events (%)', color: CHART_COLORS[0] }]} />
        </Section>
      </div>
      <Section title="Categories" description="Whole snapshot window.">
        <DataTable caption="Technology categories" columns={CATEGORY_COLUMNS} rows={data.categories.filter(matches)} rowKey={(r) => r.category}
          initialSort={{ key: 'events', direction: 'desc' }} exportFilename="technology_categories.csv" testId="technology-categories-table" />
      </Section>
      <Section title="Trending categories" description="Descriptive momentum over complete weeks only. Insufficient evidence means the minimum sample or complete-week coverage was not met.">
        <DataTable caption="Trending categories" columns={columns} rows={data.trending.categories.filter(matches)} rowKey={(r) => r.candidate_id}
          initialSort={{ key: 'contribution_growth_pct', direction: 'desc' }} exportFilename="technology_trending_categories.csv" testId="technology-trending-categories" />
      </Section>
      <Section title="Trending repositories" description="Descriptive momentum over complete weeks only.">
        <DataTable caption="Trending repositories" columns={columns} rows={data.trending.repositories.filter(matches)} rowKey={(r) => r.candidate_id}
          initialSort={{ key: 'contribution_growth_pct', direction: 'desc' }} exportFilename="technology_trending_repositories.csv" testId="technology-trending-repositories" />
      </Section>
      <DataNotes notes={envelope.notes} extra={[ENGAGEMENT_NOTE]} />
    </>
  );
}
