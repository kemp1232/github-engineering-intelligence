#!/usr/bin/env node
// Seeds wrangler's LOCAL R2 bucket and D1 database for `wrangler dev --local` and Playwright e2e.
// Never touches Cloudflare: every wrangler command runs with --local and --persist-to.
//
// Usage (from the repository root or worker/):
//   node worker/scripts/seed-local.mjs [--dir fixtures/snapshot] [--persist-to .wrangler/e2e]
//                                      [--prefix gold/] [--runs-sql worker/scripts/seed/pipeline_runs.sql]
//
//   --dir         object store root whose relative paths are R2 keys (default: fixtures/snapshot;
//                 use .local/store for a snapshot produced by a real local pipeline run)
//   --persist-to  wrangler local state directory (default: .wrangler/e2e at the repository root);
//                 pass the same value to `wrangler dev --persist-to`
//   --prefix      only upload keys under this prefix (default: gold/, the only prefix the Worker reads;
//                 use "" to upload everything)
//   --runs-sql    SQL file with pipeline_runs rows, executed after the D1 migrations
import { execFileSync } from 'node:child_process';
import { existsSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const workerDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const repoRoot = path.resolve(workerDir, '..');
const wranglerBin = path.join(workerDir, 'node_modules', 'wrangler', 'bin', 'wrangler.js');
const BUCKET = 'gei-data';
const DATABASE = 'gei-metadata';
const KEY_PATTERN = /^[A-Za-z0-9][A-Za-z0-9=._/-]*$/;
const CONTENT_TYPES = { '.json': 'application/json', '.parquet': 'application/vnd.apache.parquet', '.gz': 'application/gzip' };

function parseArgs(argv) {
  const options = {
    dir: path.join(repoRoot, 'fixtures', 'snapshot'),
    persistTo: path.join(repoRoot, '.wrangler', 'e2e'),
    prefix: 'gold/',
    runsSql: path.join(workerDir, 'scripts', 'seed', 'pipeline_runs.sql'),
  };
  const names = { '--dir': 'dir', '--persist-to': 'persistTo', '--prefix': 'prefix', '--runs-sql': 'runsSql' };
  for (let i = 0; i < argv.length; i += 1) {
    const name = names[argv[i]];
    const value = argv[i + 1];
    if (name === undefined || value === undefined) {
      console.error(`Unknown or incomplete argument: ${argv[i]}\nSee the usage notes at the top of ${path.relative(process.cwd(), fileURLToPath(import.meta.url))}.`);
      process.exit(2);
    }
    options[name] = name === 'prefix' ? value : path.resolve(process.cwd(), value);
    i += 1;
  }
  return options;
}

function listFiles(root) {
  const files = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.isFile()) files.push(full);
    }
  };
  walk(root);
  return files;
}

function wrangler(args) {
  execFileSync(process.execPath, [wranglerBin, ...args], {
    cwd: workerDir,
    stdio: ['ignore', 'pipe', 'inherit'],
    env: { ...process.env, CI: '1', WRANGLER_SEND_METRICS: 'false' },
  });
}

function main() {
  const options = parseArgs(process.argv.slice(2));
  if (!existsSync(wranglerBin)) throw new Error(`wrangler not installed at ${wranglerBin}; run pnpm install`);
  if (!existsSync(options.dir) || !statSync(options.dir).isDirectory()) throw new Error(`--dir not found: ${options.dir}`);
  if (!existsSync(path.join(options.dir, 'gold', 'current.json'))) {
    throw new Error(`${options.dir} has no gold/current.json; publish a snapshot first`);
  }

  const files = listFiles(options.dir)
    .map((file) => ({ file, key: path.relative(options.dir, file).split(path.sep).join('/') }))
    .filter(({ key }) => key.startsWith(options.prefix));
  // Upload the pointer last, so the local bucket never points at a manifest that is not there yet.
  files.sort((a, b) => Number(a.key === 'gold/current.json') - Number(b.key === 'gold/current.json'));

  console.log(`Seeding ${files.length} objects from ${options.dir} into local R2 (${options.persistTo})`);
  for (const { file, key } of files) {
    if (!KEY_PATTERN.test(key) || key.includes('..') || key.includes('//')) throw new Error(`refusing invalid key: ${key}`);
    const contentType = CONTENT_TYPES[path.extname(key)] ?? 'application/octet-stream';
    wrangler(['r2', 'object', 'put', `${BUCKET}/${key}`, '--local', '--persist-to', options.persistTo,
      '--file', file, '--content-type', contentType]);
  }

  console.log('Applying D1 migrations locally');
  wrangler(['d1', 'migrations', 'apply', DATABASE, '--local', '--persist-to', options.persistTo]);
  if (options.runsSql !== '' && existsSync(options.runsSql)) {
    console.log(`Inserting pipeline_runs from ${options.runsSql}`);
    wrangler(['d1', 'execute', DATABASE, '--local', '--persist-to', options.persistTo, '--file', options.runsSql, '--yes']);
  }
  console.log(`Done. Start the Worker with:\n  pnpm -C worker exec wrangler dev --local --persist-to ${options.persistTo} --var ENVIRONMENT:development`);
}

main();
