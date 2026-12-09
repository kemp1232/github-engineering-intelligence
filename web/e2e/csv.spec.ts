import { expect, test } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { expectLoaded } from './helpers';

test('CSV export downloads the filtered daily rows @smoke', async ({ page }) => {
  await page.goto('/');
  await expectLoaded(page, 'Overview');
  const table = page.getByTestId('overview-daily-table');
  const downloadPromise = page.waitForEvent('download');
  await table.getByRole('button', { name: /Export CSV/ }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^overview_daily_\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.csv$/);
  const text = await readFile(await download.path(), 'utf8');
  const lines = text.trimEnd().split('\r\n');
  expect(lines[0]).toBe('Date,Events,Active repos,Active actors,Non-bot actors,Bot events,PRs opened,PRs merged,Issues opened,Issue closures,Observed stars,Forks,Releases');
  expect(lines.length).toBeGreaterThan(1);
  for (const line of lines.slice(1)) expect(line).toMatch(/^\d{4}-\d{2}-\d{2}(,\d+){12}$/);
});

test('CSV export of a table with text cells (training candidates) matches the fixture', async ({ page }) => {
  await page.goto('/training');
  await expectLoaded(page, 'Training intelligence');
  const downloadPromise = page.waitForEvent('download');
  await page.getByTestId('training-repositories-table').getByRole('button', { name: /Export CSV/ }).click();
  const text = await readFile(await (await downloadPromise).path(), 'utf8');
  const lines = text.trimEnd().split('\r\n');
  expect(lines).toHaveLength(9);
  expect(lines[0]?.startsWith('Rank,Candidate,Category,Evidence,Momentum score,')).toBe(true);
  expect(lines[1]?.startsWith('1,huggingface/transformers,ai-ml,ok,74.41,')).toBe(true);
  // Insufficient evidence: empty rank and score, never 0.
  expect(lines[8]?.startsWith(',acme/widgets,other,insufficient_evidence,,')).toBe(true);
});
