import { Scale } from 'lucide-react';
import { useDataset } from '@/api/queries';
import type { DashboardDatasetResponse, TrainingCandidate, TrainingData } from '@/api/types';
import { DataTable, type Column } from '@/components/DataTable';
import { ENGAGEMENT_NOTE, TRAINING_CAVEAT_TITLE } from '@/components/labels';
import { momentumColumns } from '@/components/momentumColumns';
import { CoverageWeeks, DataNotes, Page, PageHeader, Section } from '@/components/Page';
import { EmptyState, InsufficientCoverageState, QueryView } from '@/components/StateViews';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { formatDate, formatNumber, formatScore } from '@/lib/format';
import { useFilterSearch } from '@/lib/hooks';

/** Rank and score first; insufficient-evidence candidates show no rank and an empty score. */
export function trainingColumns(search: string): Column<TrainingCandidate>[] {
  const [label, category, status, ...evidence] = momentumColumns<TrainingCandidate>(search);
  const head: Column<TrainingCandidate>[] = [
    { key: 'rank', header: 'Rank', align: 'right', sortValue: (r) => r.rank,
      cell: (r) => (r.rank === null ? <span className="text-xs text-muted-foreground" data-testid="training-rank">Not ranked</span> : <span data-testid="training-rank">{r.rank}</span>) },
  ];
  const score: Column<TrainingCandidate> = {
    key: 'score', header: 'Momentum score', align: 'right', sortValue: (r) => r.score,
    cell: (r) => <span className="font-semibold" data-testid="training-score">{formatScore(r.score)}</span>,
    description: 'Null when evidence is insufficient.',
  };
  const tail: Column<TrainingCandidate>[] = [
    { key: 'coverage', header: 'Window coverage', cell: (r) => (
      <span className="text-xs text-muted-foreground">
        {r.coverage.complete_weeks} complete · {r.coverage.partial_weeks} partial · {r.coverage.missing_weeks} missing of {r.coverage.window_weeks}
      </span>
    ), csv: (r) => `${r.coverage.complete_weeks}/${r.coverage.window_weeks} complete` },
    { key: 'eligibility', header: 'Eligibility', cell: (r) => (
      <span className="text-xs text-muted-foreground">
        weeks {r.eligibility.meets_complete_weeks ? '✓' : '✗'} · contributors {r.eligibility.meets_contributors ? '✓' : '✗'} · contributions {r.eligibility.meets_contributions ? '✓' : '✗'}
      </span>
    ), csv: (r) => (r.eligibility.eligible ? 'eligible' : 'not eligible') },
    { key: 'reasons', header: 'Reasons', cell: (r) => <span className="text-xs text-muted-foreground">{r.reasons.join('; ') || '—'}</span>, csv: (r) => r.reasons.join('; ') },
  ];
  return [...head, ...[label, category, status].filter((c) => c !== undefined), score, ...evidence, ...tail];
}

export function TrainingFormula({ data }: { data: TrainingData }) {
  const cap = data.thresholds.growth_cap_pct;
  return (
    <div className="flex flex-col gap-2 text-sm" data-testid="training-formula">
      <p className="font-mono text-xs">score = round(100 × Σ wᵢ·cᵢ / Σ wᵢ, 2), summed over components cᵢ that are not null</p>
      <ul className="grid grid-cols-1 gap-1 text-xs md:grid-cols-2">
        {Object.entries(data.weights).map(([name, weight]) => (
          <li key={name}><span className="font-mono">w={formatNumber(weight)}</span> · {name.replace(/_/g, ' ')}</li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        Growth and trend components are normalized as (clamp(growth %, −{cap}, +{cap}) + {cap}) / {2 * cap}: no change maps to 0.5. Consistency and sustained momentum
        are already shares (0–1). A candidate is ranked only with ≥ {data.thresholds.min_complete_weeks} complete weeks, ≥ {formatNumber(data.thresholds.min_qualifying_contributors)} qualifying
        contributors and ≥ {formatNumber(data.thresholds.min_qualifying_contribution_events)} qualifying contribution events; otherwise it shows “insufficient evidence”, no rank and no score.
      </p>
    </div>
  );
}

export function TrainingPage() {
  const query = useDataset('training');
  return (
    <Page>
      <PageHeader
        title="Training intelligence"
        description="Technology ecosystems and repositories to investigate for upskilling, ranked by evidenced momentum in public activity over complete weeks."
      />
      <QueryView query={query} label="training intelligence">{(envelope) => <TrainingContent envelope={envelope} />}</QueryView>
    </Page>
  );
}

function TrainingContent({ envelope }: { envelope: DashboardDatasetResponse<'training'> }) {
  const search = useFilterSearch();
  const data = envelope.data;
  const columns = trainingColumns(search);
  const completeWeeks = data.window.filter((w) => w.status === 'complete').length;
  const enoughWeeks = completeWeeks >= data.thresholds.min_complete_weeks;

  return (
    <>
      <Alert variant="info" data-testid="training-caveat">
        <Scale aria-hidden />
        <AlertTitle>{TRAINING_CAVEAT_TITLE}</AlertTitle>
        <AlertDescription>
          <p>{data.caveat}</p>
          <p className="mt-1">These are candidates to investigate, not recommendations. {ENGAGEMENT_NOTE}</p>
        </AlertDescription>
      </Alert>
      <Section title="Evaluation window" description={`Last ${data.window_weeks} weeks. Evaluation weeks (complete only): ${data.evaluation_weeks.map((w) => formatDate(w)).join(', ') || 'none'}.`}>
        <CoverageWeeks weeks={data.window} />
        {!enoughWeeks && (
          <div className="mt-3">
            <InsufficientCoverageState
              title="Insufficient evidence"
              message={`Only ${completeWeeks} complete week(s) are available; momentum ranking needs at least ${data.thresholds.min_complete_weeks}. Candidates are listed without rank or score.`}
            />
          </div>
        )}
      </Section>
      <Section title="Score formula" description="Weights and thresholds come from config/analytics.yml (training).">
        <TrainingFormula data={data} />
      </Section>
      <Section title="Technology ecosystems" description="Categories from config/technology_rules.yml.">
        {data.technologies.length === 0 ? <EmptyState title="No candidates" message="No technology category had activity in the window." /> : (
          <DataTable caption="Technology candidates" columns={columns} rows={data.technologies} rowKey={(r) => r.candidate_id}
            initialSort={{ key: 'rank', direction: 'asc' }} exportFilename="training_technologies.csv" testId="training-technologies-table" />
        )}
      </Section>
      <Section title="Repositories" description="Top repositories by momentum; each row shows its evidence, sample and coverage.">
        {data.repositories.length === 0 ? <EmptyState title="No candidates" message="No repository had activity in the window." /> : (
          <DataTable caption="Repository candidates" columns={columns} rows={data.repositories} rowKey={(r) => r.candidate_id}
            initialSort={{ key: 'rank', direction: 'asc' }} exportFilename="training_repositories.csv" testId="training-repositories-table" />
        )}
      </Section>
      <DataNotes notes={envelope.notes} />
    </>
  );
}
