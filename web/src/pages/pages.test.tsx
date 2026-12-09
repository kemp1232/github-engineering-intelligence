import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { errorBody, jsonResponse, renderApp, stubApi } from '@/test/fixtures';

async function heading(name: RegExp | string) {
  return screen.findByRole('heading', { level: 1, name });
}

describe('dashboard pages render the golden snapshot', () => {
  it('Overview: metric cards, coverage warning for the partial week, daily table', async () => {
    stubApi();
    renderApp('/');
    await heading('Overview');
    expect((await screen.findAllByTestId('metric-card')).length).toBeGreaterThanOrEqual(8);
    expect(screen.getByRole('region', { name: 'Observed star acquisition' })).toBeInTheDocument();
    expect(screen.getByTestId('coverage-warning')).toHaveTextContent('Partial coverage (21.4%)');
    expect(within(screen.getByTestId('overview-daily-table')).getAllByRole('row').length).toBeGreaterThan(1);
    expect(screen.queryByTestId('state-error')).not.toBeInTheDocument();
  });

  it('Overview: the date range filter narrows the observed totals', async () => {
    stubApi();
    renderApp('/?from=2026-11-02&to=2026-11-02');
    await heading('Overview');
    const events = await screen.findByRole('region', { name: 'Observed events' });
    expect(within(events).getByTestId('metric-value')).toHaveTextContent('206');
    expect(screen.queryByTestId('coverage-warning')).not.toBeInTheDocument();
  });

  it('Contributors: retention only for coverage-eligible weeks; newly observed wording', async () => {
    stubApi();
    renderApp('/contributors');
    await heading('Contributors');
    const retention = await screen.findByRole('region', { name: 'Weekly retention' });
    expect(within(retention).getByTestId('metric-value')).toHaveTextContent('100.0%');
    const weekly = screen.getByTestId('contributors-weekly-table');
    expect(within(weekly).getAllByText('Insufficient coverage').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByTestId('data-notes')).toHaveTextContent('newly observed');
    expect(screen.getByTestId('data-notes')).toHaveTextContent('heuristic');
  });

  it('Contributors: a range without an eligible week shows insufficient coverage', async () => {
    stubApi();
    renderApp('/contributors?from=2026-11-16&to=2026-11-17');
    await heading('Contributors');
    const retention = await screen.findByRole('region', { name: 'Weekly retention' });
    expect(within(retention).getByTestId('metric-value')).toHaveTextContent('—');
    expect(screen.getAllByTestId('state-insufficient').length).toBeGreaterThanOrEqual(1);
  });

  it('PRs & Issues: durations show sample sizes', async () => {
    stubApi();
    renderApp('/pull-requests-issues');
    await heading('Pull requests & issues');
    const merge = await screen.findByRole('region', { name: 'Time to merge (median)' });
    expect(merge).toHaveTextContent('1d 6h');
    expect(merge).toHaveTextContent('n = 331 measurable; not measurable: merge not observed 246');
  });

  it('Emerging technology: categories and trending tables with the engagement caveat', async () => {
    stubApi();
    renderApp('/technology');
    await heading('Emerging technology');
    expect(within(await screen.findByTestId('technology-categories-table')).getByText('ai-ml')).toBeInTheDocument();
    expect(screen.getByTestId('technology-trending-repositories')).toHaveTextContent('huggingface/transformers');
    expect(screen.getByTestId('data-notes')).toHaveTextContent('proxy for interest, not proof of adoption');
  });

  it('Repository health: formula shown, insufficient evidence has no score', async () => {
    stubApi();
    renderApp('/repository-health');
    await heading('Repository health');
    expect(await screen.findByTestId('health-formula')).toHaveTextContent('w=0.3');
    const table = screen.getByTestId('repository-health-table');
    const acme = within(table).getByRole('link', { name: 'acme/widgets' }).closest('tr');
    expect(acme).not.toBeNull();
    expect(within(acme as HTMLElement).getByTestId('evidence-badge')).toHaveTextContent('Insufficient evidence');
    expect(within(acme as HTMLElement).getByTestId('health-score')).toHaveTextContent('—');
    expect(acme).toHaveTextContent('events 12 < 50');
  });

  it('Training: caveat, ranked candidates, insufficient evidence without rank or score', async () => {
    stubApi();
    renderApp('/training');
    await heading('Training intelligence');
    expect(await screen.findByTestId('training-caveat')).toHaveTextContent('Requires business relevance assessment');
    const table = screen.getByTestId('training-repositories-table');
    const first = within(table).getAllByRole('row')[1];
    expect(within(first as HTMLElement).getByTestId('training-rank')).toHaveTextContent('1');
    expect(first).toHaveTextContent('huggingface/transformers');
    const acme = within(table).getByRole('link', { name: 'acme/widgets' }).closest('tr') as HTMLElement;
    expect(within(acme).getByTestId('training-rank')).toHaveTextContent('Not ranked');
    expect(within(acme).getByTestId('training-score')).toHaveTextContent('—');
    expect(within(acme).getByTestId('evidence-badge')).toHaveTextContent('Insufficient evidence');
  });

  it('Pipeline: snapshot, coverage weeks and live runs', async () => {
    stubApi();
    renderApp('/pipeline');
    await heading('Pipeline & data quality');
    expect(await screen.findByTestId('pipeline-snapshot')).toHaveTextContent('20261201T000000Z-33a66c89');
    expect(screen.getByTestId('budget-level')).toHaveTextContent('ok');
    expect(within(await screen.findByTestId('pipeline-runs-table')).getByText('HTTP 503')).toBeInTheDocument();
    expect(within(screen.getByTestId('pipeline-coverage-table')).getAllByRole('row')).toHaveLength(4);
  });

  it('Pipeline: a failing runs endpoint shows an error without hiding the snapshot', async () => {
    stubApi({ '/api/pipeline/runs': () => jsonResponse(errorBody('internal', 'D1 unavailable.'), 500) });
    renderApp('/pipeline');
    expect(await screen.findByTestId('pipeline-snapshot')).toBeInTheDocument();
    expect(await screen.findByTestId('state-error')).toHaveTextContent('D1 unavailable.');
  });

  it('Repository detail: summary, health and retention', async () => {
    stubApi();
    renderApp('/repositories/101');
    await heading('huggingface/transformers');
    expect(await screen.findByTestId('repository-health')).toHaveTextContent('63.6');
    expect(screen.getByRole('region', { name: 'Time to merge (median)' })).toHaveTextContent('62 merged');
    expect(within(screen.getByTestId('repository-weekly-table')).getAllByRole('row').length).toBeGreaterThan(1);
  });

  it('Repository detail: insufficient evidence repository and unknown ids', async () => {
    stubApi();
    renderApp('/repositories/108');
    await heading('acme/widgets');
    expect(await screen.findByTestId('repository-health')).toHaveTextContent('Insufficient evidence');
    expect(screen.getByTestId('health-score')).toHaveTextContent('—');
  });

  it('Repository detail: not indexed id shows a not-found state', async () => {
    stubApi();
    renderApp('/repositories/999');
    expect(await heading('Repository not indexed')).toBeInTheDocument();
  });

  it('Repository detail: invalid id never calls the API', async () => {
    const fetchMock = stubApi();
    renderApp('/repositories/abc');
    expect(await heading('Repository not found')).toBeInTheDocument();
    expect(fetchMock.mock.calls.map(([input]) => String(input)).some((url) => url.includes('/api/repositories/'))).toBe(false);
  });

  it('shows the error state when no snapshot is published', async () => {
    stubApi({ '/api/datasets/overview': () => jsonResponse(errorBody('snapshot_unavailable', 'No published snapshot.'), 503) });
    renderApp('/');
    expect(await screen.findByTestId('state-error', {}, { timeout: 4000 })).toHaveTextContent('No published snapshot available');
  });

  it('renders the not-found page for unknown paths', async () => {
    stubApi();
    renderApp('/nope');
    expect(await heading('Page not found')).toBeInTheDocument();
  });
});
