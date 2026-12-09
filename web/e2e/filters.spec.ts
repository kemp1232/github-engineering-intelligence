import { expect, test } from '@playwright/test';
import { expectLoaded } from './helpers';

test('the date range updates the URL and the values, and survives navigation', async ({ page }) => {
  await page.goto('/');
  await expectLoaded(page, 'Overview');
  const events = page.getByRole('region', { name: 'Observed events' }).getByTestId('metric-value');
  const allData = await events.textContent();

  await page.getByRole('textbox', { name: 'From', exact: true }).fill('2026-11-02');
  await page.getByRole('textbox', { name: 'To', exact: true }).fill('2026-11-02');
  await expect(page).toHaveURL(/from=2026-11-02&to=2026-11-02/);
  await expect(events).toHaveText('206');
  expect(allData).not.toBe('206');
  await expect(page.getByTestId('coverage-warning')).toHaveCount(0);

  await page.getByRole('navigation', { name: 'Dashboards' }).getByRole('link', { name: 'Contributors' }).click();
  await expect(page).toHaveURL(/\/contributors\?from=2026-11-02&to=2026-11-02/);
  await expectLoaded(page, 'Contributors');

  await page.getByRole('button', { name: 'All data' }).click();
  await expect(page).toHaveURL(/from=2026-11-02&to=2026-11-17/);
});

test('out-of-range URL dates are clamped to the data range', async ({ page }) => {
  await page.goto('/?from=2020-01-01&to=2030-01-01');
  await expectLoaded(page, 'Overview');
  await expect(page.getByRole('textbox', { name: 'From', exact: true })).toHaveValue('2026-11-02');
  await expect(page.getByRole('textbox', { name: 'To', exact: true })).toHaveValue('2026-11-17');
});
