import { expect, test } from '@playwright/test';
import { expectLoaded } from './helpers';

test('repository search opens the detail page @smoke', async ({ page, request }) => {
  // Pick a repository from the live index so the test also works on a pipeline-produced snapshot.
  const index = await request.get('/api/repositories?limit=1');
  expect(index.ok()).toBe(true);
  const [first] = (await index.json() as { items: { repo_id: number; repository: string }[] }).items;
  expect(first).toBeDefined();
  const repository = first?.repository ?? '';

  await page.goto('/');
  await expectLoaded(page, 'Overview');
  const search = page.getByRole('combobox', { name: 'Search repositories' });
  await search.fill(repository.slice(0, 40));
  const option = page.getByRole('option', { name: new RegExp(repository.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')) }).first();
  await expect(option).toBeVisible();
  await search.press('ArrowDown');
  await search.press('Enter');
  await expect(page).toHaveURL(new RegExp(`/repositories/${String(first?.repo_id)}`));
  await expectLoaded(page, repository);
  await expect(page.getByTestId('metric-card')).toHaveCount(4);
  await expect(page.getByTestId('repository-weekly-table')).toBeVisible();
});

test('an unindexed repository id shows a not-indexed state', async ({ page }) => {
  await page.goto('/repositories/999999');
  await expect(page.getByRole('heading', { level: 1, name: 'Repository not indexed' })).toBeVisible();
});

test('search without matches says so', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('combobox', { name: 'Search repositories' }).fill('no-such-repo-zzz');
  await expect(page.getByText(/No indexed repository matches/)).toBeVisible();
});
