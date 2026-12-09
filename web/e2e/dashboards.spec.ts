import { expect, test } from '@playwright/test';
import { expectLoaded, trackErrors } from './helpers';

test('overview shows metric cards, charts and the partial-week coverage warning', async ({ page }) => {
  await page.goto('/');
  await expectLoaded(page, 'Overview');
  await expect(page.getByTestId('metric-card')).toHaveCount(8);
  await expect(page.getByRole('region', { name: 'Observed star acquisition' })).toBeVisible();
  await expect(page.getByTestId('time-series-chart').first().locator('svg.recharts-surface[role="application"]')).toBeVisible();
  await expect(page.getByTestId('time-series-chart').first().locator('path.recharts-line-curve')).toHaveCount(2);
  const warning = page.getByTestId('coverage-warning');
  await expect(warning).toContainText('Partial coverage (21.4%)');
  await expect(warning).toContainText('36/168 h');
});

test('metric definitions are shown in a tooltip', async ({ page }) => {
  await page.goto('/');
  await expectLoaded(page, 'Overview');
  await page.getByRole('button', { name: 'Definition of PRs merged' }).focus();
  await expect(page.getByRole('tooltip')).toContainText("PullRequestEvent with action 'merged'.");
});

test('contributors reports retention only for fully covered weeks', async ({ page }) => {
  await page.goto('/contributors');
  await expectLoaded(page, 'Contributors');
  await expect(page.getByRole('region', { name: 'Weekly retention' }).getByTestId('metric-value')).toHaveText('100.0%');
  const weekly = page.getByTestId('contributors-weekly-table');
  await expect(weekly.getByRole('row')).toHaveCount(4);
  await expect(weekly.getByText('Insufficient coverage')).toHaveCount(2);
  await expect(page.getByTestId('data-notes')).toContainText('newly observed');
});

test('PR and issue durations show sample sizes', async ({ page }) => {
  await page.goto('/pull-requests-issues');
  await expectLoaded(page, 'Pull requests & issues');
  const merge = page.getByRole('region', { name: 'Time to merge (median)' });
  await expect(merge).toContainText('1d 6h');
  await expect(merge).toContainText('n = 331 measurable');
  await expect(page.getByTestId('bar-chart').first().locator('svg.recharts-surface[role="application"]')).toBeVisible();
  await expect(page.getByTestId('bar-chart').first().locator('path.recharts-rectangle').first()).toBeVisible();
});

test('emerging technology lists categories and trending candidates; the category filter narrows tables', async ({ page }) => {
  // Also proves the CSP allows the Radix Select (it injects a <style> element while open).
  const errors = trackErrors(page);
  await page.goto('/technology');
  await expectLoaded(page, 'Emerging technology');
  const categories = page.getByTestId('technology-categories-table');
  await expect(categories.getByRole('row')).toHaveCount(8);
  await page.getByRole('combobox', { name: 'Category' }).click();
  await page.getByRole('option', { name: 'databases' }).click();
  await expect(categories.getByRole('row')).toHaveCount(2);
  await expect(page.getByTestId('technology-trending-repositories')).toContainText('postgres/postgres');
  await expect(page.getByTestId('data-notes')).toContainText('proxy for interest, not proof of adoption');
  expect(errors, `console errors: ${errors.join('\n')}`).toEqual([]);
});

test('repository health shows the formula and scores with samples', async ({ page }) => {
  await page.goto('/repository-health');
  await expectLoaded(page, 'Repository health');
  await expect(page.getByTestId('health-formula')).toContainText('score = round(100 × Σ wᵢ·cᵢ / Σ wᵢ, 2)');
  const firstRow = page.getByTestId('repository-health-table').getByRole('row').nth(1);
  await expect(firstRow).toContainText('facebook/react');
  await expect(firstRow.getByTestId('health-score')).toHaveText('72.7');
});

test('training intelligence carries the business relevance caveat and ranks candidates', async ({ page }) => {
  await page.goto('/training');
  await expectLoaded(page, 'Training intelligence');
  await expect(page.getByTestId('training-caveat')).toContainText('Requires business relevance assessment');
  const firstTech = page.getByTestId('training-technologies-table').getByRole('row').nth(1);
  await expect(firstTech.getByTestId('training-rank')).toHaveText('1');
  await expect(firstTech).toContainText('ai-ml');
});

test('pipeline shows the snapshot, quality and seeded D1 runs', async ({ page }) => {
  await page.goto('/pipeline');
  await expectLoaded(page, 'Pipeline & data quality');
  await expect(page.getByTestId('pipeline-snapshot')).toContainText('20261201T000000Z-33a66c89');
  await expect(page.getByTestId('budget-level')).toHaveText('ok');
  const runs = page.getByTestId('pipeline-runs-table');
  await expect(runs.getByRole('row')).toHaveCount(6);
  await expect(runs).toContainText('Archive download failed after 4 attempts (HTTP 503).');
});
