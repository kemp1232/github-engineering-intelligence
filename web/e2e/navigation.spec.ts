import { expect, test } from '@playwright/test';
import { DASHBOARDS, expectLoaded, trackErrors } from './helpers';

test('sidebar reaches all seven dashboards and each renders data @smoke', async ({ page }) => {
  const errors = trackErrors(page);
  await page.goto('/');
  await expectLoaded(page, 'Overview');
  const nav = page.getByRole('navigation', { name: 'Dashboards' });
  await expect(nav.getByRole('link')).toHaveCount(7);
  for (const dashboard of DASHBOARDS) {
    await nav.getByRole('link', { name: dashboard.nav }).click();
    await expect(page).toHaveURL(new RegExp(`${dashboard.path === '/' ? '/' : dashboard.path}(\\?.*)?$`));
    await expectLoaded(page, dashboard.heading);
    await expect(nav.getByRole('link', { name: dashboard.nav })).toHaveAttribute('aria-current', 'page');
    // Every dashboard shows numbers or tables from the snapshot, plus the data notes.
    await expect(page.getByTestId('data-notes')).toBeVisible();
  }
  expect(errors, `console errors: ${errors.join('\n')}`).toEqual([]);
});

test('deep links load directly (SPA fallback) and unknown paths show the not-found page @smoke', async ({ page }) => {
  for (const dashboard of DASHBOARDS) {
    await page.goto(dashboard.path);
    await expectLoaded(page, dashboard.heading);
  }
  await page.goto('/does-not-exist');
  await expect(page.getByRole('heading', { level: 1, name: 'Page not found' })).toBeVisible();
});

test('static assets and the API carry the security headers @smoke', async ({ request }) => {
  const html = await request.get('/contributors');
  expect(html.status()).toBe(200);
  const csp = html.headers()['content-security-policy'] ?? '';
  expect(csp).toContain("script-src 'self'");
  expect(csp).toContain("frame-ancestors 'none'");
  expect(csp).not.toContain("'unsafe-eval'");
  expect(html.headers()['x-content-type-options']).toBe('nosniff');
  expect(html.headers()['x-frame-options']).toBe('DENY');
  expect(html.headers()['referrer-policy']).toBe('no-referrer');

  const api = await request.get('/api/manifest');
  expect(api.status()).toBe(200);
  expect(api.headers()['x-content-type-options']).toBe('nosniff');
  expect(api.headers()['etag']).toMatch(/^W\//);
});
