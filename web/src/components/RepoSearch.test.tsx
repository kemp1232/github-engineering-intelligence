import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes, useLocation } from 'react-router';
import { describe, expect, it } from 'vitest';
import { renderWithProviders, stubApi } from '@/test/fixtures';
import { RepoSearch } from './RepoSearch';

function Location() {
  const location = useLocation();
  return <p data-testid="location">{location.pathname}{location.search}</p>;
}

function Harness() {
  return (
    <>
      <RepoSearch />
      <Routes>
        <Route path="*" element={<Location />} />
      </Routes>
    </>
  );
}

function searchCalls(fetchMock: ReturnType<typeof stubApi>): string[] {
  return fetchMock.mock.calls.map(([input]) => String(input)).filter((url) => url.startsWith('/api/repositories?'));
}

describe('RepoSearch', () => {
  it('debounces typing into a single search request', async () => {
    const user = userEvent.setup();
    const fetchMock = stubApi();
    renderWithProviders(<Harness />, '/?from=2026-11-03&to=2026-11-10');
    await user.type(screen.getByRole('combobox', { name: 'Search repositories' }), 'duck');
    expect(await screen.findByRole('option', { name: /duckdb\/duckdb/ })).toBeInTheDocument();
    expect(searchCalls(fetchMock)).toEqual(['/api/repositories?q=duck&limit=8']);
  });

  it('selects a result with the keyboard and keeps the date range', async () => {
    const user = userEvent.setup();
    stubApi();
    renderWithProviders(<Harness />, '/?from=2026-11-03&to=2026-11-10');
    const input = screen.getByRole('combobox', { name: 'Search repositories' });
    await user.type(input, 'o');
    await screen.findAllByRole('option');
    await user.keyboard('{ArrowDown}{ArrowDown}');
    const options = screen.getAllByRole('option');
    expect(options[1]).toHaveAttribute('aria-selected', 'true');
    const second = options[1]?.textContent ?? '';
    await user.keyboard('{Enter}');
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/repositories\/\d+\?from=2026-11-03&to=2026-11-10$/));
    expect(second).not.toBe('');
  });

  it('says when nothing matches', async () => {
    const user = userEvent.setup();
    stubApi();
    renderWithProviders(<Harness />);
    await user.type(screen.getByRole('combobox', { name: 'Search repositories' }), 'zzzz');
    expect(await screen.findByText(/No indexed repository matches/)).toBeInTheDocument();
  });
});
