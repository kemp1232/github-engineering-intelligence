import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ApiClientError } from '@/api/client';
import type { CoverageSummary } from '@/api/types';
import { formatPercent } from '@/lib/format';
import { renderWithProviders } from '@/test/fixtures';
import { CoverageBadge, CoverageWarning } from './CoverageWarning';
import { DataTable, type Column } from './DataTable';
import { MetricCard } from './MetricCard';
import { EmptyState, ErrorState, InsufficientCoverageState, LoadingState } from './StateViews';

describe('MetricCard', () => {
  it('shows the definition tooltip when the info button gets keyboard focus', async () => {
    const user = userEvent.setup();
    renderWithProviders(<MetricCard label="PRs merged" value={1234} definition="PullRequestEvent with action 'merged'." sample="n = 16 days" />);
    expect(screen.getByTestId('metric-value')).toHaveTextContent('1,234');
    expect(screen.getByText('n = 16 days')).toBeInTheDocument();
    await user.tab();
    expect(screen.getByRole('button', { name: 'Definition of PRs merged' })).toHaveFocus();
    expect(await screen.findByRole('tooltip')).toHaveTextContent("PullRequestEvent with action 'merged'.");
  });

  it('renders null as not available with the reason, never as 0', () => {
    renderWithProviders(<MetricCard label="Weekly retention" value={null} format={formatPercent} nullReason="Needs complete weeks." />);
    expect(screen.getByTestId('metric-value')).toHaveTextContent('—');
    expect(screen.getByTestId('metric-value')).not.toHaveTextContent('0');
    expect(screen.getByText('Needs complete weeks.')).toBeInTheDocument();
  });
});

interface Row { name: string; value: number | null }
const COLUMNS: Column<Row>[] = [
  { key: 'name', header: 'Name', cell: (r) => r.name, sortValue: (r) => r.name },
  { key: 'value', header: 'Value', cell: (r) => String(r.value ?? '—'), sortValue: (r) => r.value, align: 'right' },
];

function cellTexts(column: number): string[] {
  const rows = screen.getAllByRole('row').slice(1);
  return rows.map((row) => within(row).getAllByRole('cell')[column]?.textContent ?? '');
}

describe('DataTable', () => {
  const rows: Row[] = [{ name: 'b', value: 2 }, { name: 'a', value: null }, { name: 'c', value: 3 }, { name: 'd', value: 1 }];

  it('sorts descending then ascending, keeping nulls last', async () => {
    const user = userEvent.setup();
    renderWithProviders(<DataTable caption="t" columns={COLUMNS} rows={rows} rowKey={(r) => r.name} />);
    const header = screen.getByRole('button', { name: /Value/ });
    await user.click(header);
    expect(screen.getByRole('columnheader', { name: /Value/ })).toHaveAttribute('aria-sort', 'descending');
    expect(cellTexts(1)).toEqual(['3', '2', '1', '—']);
    await user.click(header);
    expect(screen.getByRole('columnheader', { name: /Value/ })).toHaveAttribute('aria-sort', 'ascending');
    expect(cellTexts(1)).toEqual(['1', '2', '3', '—']);
  });

  it('paginates within bounds', async () => {
    const user = userEvent.setup();
    const many: Row[] = Array.from({ length: 23 }, (_, i) => ({ name: `r${String(i).padStart(2, '0')}`, value: i }));
    renderWithProviders(<DataTable caption="t" columns={COLUMNS} rows={many} rowKey={(r) => r.name} pageSize={10} initialSort={{ key: 'name', direction: 'asc' }} />);
    const prev = screen.getByRole('button', { name: 'Previous page' });
    const next = screen.getByRole('button', { name: 'Next page' });
    expect(screen.getByText('Page 1 of 3')).toBeInTheDocument();
    expect(prev).toBeDisabled();
    await user.click(next);
    await user.click(next);
    expect(screen.getByText('Page 3 of 3')).toBeInTheDocument();
    expect(next).toBeDisabled();
    expect(cellTexts(0)).toEqual(['r20', 'r21', 'r22']);
  });

  it('shows the empty state and a disabled export without rows', () => {
    renderWithProviders(<DataTable caption="t" columns={COLUMNS} rows={[]} rowKey={(r) => r.name} exportFilename="x.csv" emptyTitle="Nothing here" />);
    expect(screen.getByTestId('state-empty')).toHaveTextContent('Nothing here');
    expect(screen.getByRole('button', { name: /Export CSV/ })).toBeDisabled();
  });

  it('exports every sorted row as guarded CSV', async () => {
    const user = userEvent.setup();
    const created: Blob[] = [];
    vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => { created.push(blob as Blob); return 'blob:test'; });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    renderWithProviders(<DataTable caption="t" columns={COLUMNS} rows={[{ name: '=cmd()', value: 1 }, { name: 'ok', value: 2 }]} rowKey={(r) => r.name}
      initialSort={{ key: 'value', direction: 'desc' }} exportFilename="table.csv" />);
    await user.click(screen.getByRole('button', { name: /Export CSV/ }));
    expect(click).toHaveBeenCalledTimes(1);
    expect(await created[0]?.text()).toBe("Name,Value\r\nok,2\r\n'=cmd(),1\r\n");
  });
});

describe('StateViews', () => {
  it('renders loading, empty, error and insufficient-coverage states', async () => {
    const user = userEvent.setup();
    const retry = vi.fn();
    renderWithProviders(
      <>
        <LoadingState label="overview" />
        <EmptyState title="No rows" message="Nothing observed." />
        <ErrorState error={new ApiClientError('snapshot_unavailable', 503, 'No snapshot published.')} onRetry={retry} />
        <InsufficientCoverageState message="Needs two complete weeks." />
      </>,
    );
    expect(screen.getByRole('status')).toHaveTextContent('Loading overview');
    expect(screen.getByTestId('state-empty')).toHaveTextContent('Nothing observed.');
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('No published snapshot available');
    expect(alert).toHaveTextContent('code: snapshot_unavailable');
    await user.click(within(alert).getByRole('button', { name: /Retry/ }));
    expect(retry).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('state-insufficient')).toHaveTextContent('Needs two complete weeks.');
  });
});

describe('CoverageWarning', () => {
  const coverage: CoverageSummary = {
    complete_weeks: 1, latest_complete_week: '2026-11-02',
    weeks: [
      { week_start: '2026-11-02', expected_hours: 168, ingested_hours: 168, transformed_hours: 168, verified_hours: 168, verified_pct: 100, status: 'complete' },
      { week_start: '2026-11-09', expected_hours: 168, ingested_hours: 36, transformed_hours: 36, verified_hours: 36, verified_pct: 21.43, status: 'partial' },
    ],
  };

  it('lists partial and missing weeks in the range', () => {
    renderWithProviders(<CoverageWarning coverage={coverage} range={{ from: '2026-11-02', to: '2026-11-17' }} />);
    const warning = screen.getByTestId('coverage-warning');
    const badges = within(warning).getAllByTestId('coverage-badge');
    expect(badges.map((b) => b.dataset.status)).toEqual(['partial', 'missing']);
    expect(warning).toHaveTextContent('36/168 h');
    expect(warning).toHaveTextContent('Partial coverage (21.4%)');
  });

  it('renders nothing when every week in the range is complete', () => {
    renderWithProviders(<CoverageWarning coverage={coverage} range={{ from: '2026-11-02', to: '2026-11-08' }} />);
    expect(screen.queryByTestId('coverage-warning')).not.toBeInTheDocument();
  });

  it('labels badge statuses', () => {
    renderWithProviders(<CoverageBadge status="missing" />);
    expect(screen.getByTestId('coverage-badge')).toHaveTextContent('No coverage');
  });
});
