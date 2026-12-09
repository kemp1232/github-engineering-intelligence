import { expect, type Page } from '@playwright/test';

export const DASHBOARDS = [
  { nav: 'Overview', path: '/', heading: 'Overview' },
  { nav: 'Contributors', path: '/contributors', heading: 'Contributors' },
  { nav: 'PRs & Issues', path: '/pull-requests-issues', heading: 'Pull requests & issues' },
  { nav: 'Emerging Technology', path: '/technology', heading: 'Emerging technology' },
  { nav: 'Repository Health', path: '/repository-health', heading: 'Repository health' },
  { nav: 'Training Intelligence', path: '/training', heading: 'Training intelligence' },
  { nav: 'Pipeline & Data Quality', path: '/pipeline', heading: 'Pipeline & data quality' },
] as const;

/** Collects console errors and page errors (CSP violations surface as console errors). */
export function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
  page.on('pageerror', (error) => errors.push(error.message));
  return errors;
}

/** Waits until the page left its loading state and shows no error state. */
export async function expectLoaded(page: Page, heading: string): Promise<void> {
  await expect(page.getByRole('heading', { level: 1, name: heading })).toBeVisible();
  await expect(page.getByTestId('state-loading')).toHaveCount(0);
  await expect(page.getByTestId('state-error')).toHaveCount(0);
}
