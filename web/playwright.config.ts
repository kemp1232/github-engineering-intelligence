import { defineConfig, devices } from '@playwright/test';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// End-to-end tests against a real `wrangler dev --local`: the Worker API plus the built SPA
// (web/dist, served as Workers Static Assets). Playwright starts and stops the server.
//
// Default: the golden snapshot (fixtures/snapshot) seeded into .wrangler/e2e-web.
// GEI_E2E_SNAPSHOT_DIR=<store root>: a snapshot produced by a real local pipeline run, seeded with
// --prefix gold/ into .wrangler/e2e-web-real; only specs tagged @smoke run against it.
const webDir = path.dirname(fileURLToPath(import.meta.url));
const workerDir = path.resolve(webDir, '..', 'worker');
const repoRoot = path.resolve(webDir, '..');
const realSnapshot = process.env.GEI_E2E_SNAPSHOT_DIR;
const persistTo = path.join(repoRoot, '.wrangler', realSnapshot === undefined ? 'e2e-web' : 'e2e-web-real');
const port = Number(process.env.GEI_E2E_PORT ?? '3602');
const inspectorPort = port + 10;

if (!existsSync(path.join(webDir, 'dist', 'index.html'))) {
  throw new Error('web/dist is missing: run `pnpm -C web build` before `pnpm -C web e2e`.');
}

const seedArgs = ['--persist-to', JSON.stringify(persistTo), '--prefix', 'gold/'];
if (realSnapshot !== undefined) seedArgs.push('--dir', JSON.stringify(path.resolve(realSnapshot)));
const wrangler = JSON.stringify(path.join(workerDir, 'node_modules', 'wrangler', 'bin', 'wrangler.js'));

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  reporter: [['list']],
  outputDir: 'test-results',
  ...(realSnapshot === undefined ? { grepInvert: /@real-only/ } : { grep: /@smoke/ }),
  use: {
    baseURL: `http://127.0.0.1:${String(port)}`,
    acceptDownloads: true,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    cwd: workerDir,
    command: [
      `node scripts/seed-local.mjs ${seedArgs.join(' ')}`,
      `node ${wrangler} dev --local --persist-to ${JSON.stringify(persistTo)} --ip 127.0.0.1 --port ${String(port)}`
        + ` --inspector-port ${String(inspectorPort)} --var ENVIRONMENT:development --show-interactive-dev-session=false --log-level warn`,
    ].join(' && '),
    url: `http://127.0.0.1:${String(port)}/api/health`,
    reuseExistingServer: false,
    timeout: 240_000,
    stdout: 'ignore',
    stderr: 'pipe',
    env: { CI: '1', WRANGLER_SEND_METRICS: 'false', NO_UPDATE_NOTIFIER: '1' },
  },
});
