import { expect, test } from '@playwright/test';
import { expectLoaded } from './helpers';

test('insufficient evidence: no rank and no score in training, no health score', async ({ page }) => {
  await page.goto('/training');
  await expectLoaded(page, 'Training intelligence');
  const acme = page.getByTestId('training-repositories-table').getByRole('row').filter({ hasText: 'acme/widgets' });
  await expect(acme.getByTestId('evidence-badge')).toHaveText('Insufficient evidence');
  await expect(acme.getByTestId('training-rank')).toHaveText('Not ranked');
  await expect(acme.getByTestId('training-score')).toHaveText('—');
  await expect(acme).toContainText('qualifying_contributors 2 < 3');

  await page.goto('/repository-health');
  await expectLoaded(page, 'Repository health');
  const row = page.getByTestId('repository-health-table').getByRole('row').filter({ hasText: 'acme/widgets' });
  await expect(row.getByTestId('evidence-badge')).toHaveText('Insufficient evidence');
  await expect(row.getByTestId('health-score')).toHaveText('—');

  await page.goto('/repositories/108');
  await expectLoaded(page, 'acme/widgets');
  await expect(page.getByTestId('repository-health')).toContainText('Insufficient evidence');
});

test('a range inside the partial week shows insufficient coverage instead of retention', async ({ page }) => {
  await page.goto('/contributors?from=2026-11-16&to=2026-11-17');
  await expectLoaded(page, 'Contributors');
  await expect(page.getByRole('region', { name: 'Weekly retention' }).getByTestId('metric-value')).toHaveText('—');
  await expect(page.getByTestId('state-insufficient').first()).toBeVisible();
  await expect(page.getByTestId('coverage-warning')).toContainText('Partial coverage');
});

test('the API rejects invalid parameters with the JSON error envelope @smoke', async ({ request }) => {
  const response = await request.get('/api/pipeline/runs?limit=999');
  expect(response.status()).toBe(400);
  expect(await response.json()).toEqual({ error: { code: 'invalid_parameter', message: expect.any(String) } });
});

test('real snapshot: incomplete coverage is reported, never drawn as zero @smoke @real-only', async ({ page }) => {
  await page.goto('/training');
  await expectLoaded(page, 'Training intelligence');
  await expect(page.getByTestId('training-caveat')).toContainText('Requires business relevance assessment');
  await page.goto('/');
  await expectLoaded(page, 'Overview');
  await expect(page.getByTestId('coverage-warning')).toBeVisible();
});
