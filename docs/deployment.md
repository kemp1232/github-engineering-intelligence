# Deployment

> **Status: prepared, not executed.** No Cloudflare resource, GitHub environment or secret
> has been created for this project. Each command below has to be run once by the account
> owner. Values in `<angle brackets>` are placeholders: never commit real credentials.

Run the commands from the repository root after `make setup`. Wrangler is a workspace
dependency, so it is always invoked as `pnpm -C worker exec wrangler …`.

```mermaid
flowchart TB
  A[1 wrangler login] --> B[2 R2 subscription checkout<br/>dashboard, manual]
  B --> C[3 create bucket gei-data]
  A --> D[4 create D1 gei-metadata<br/>id into wrangler.jsonc]
  C --> E[5 R2 API token]
  D --> F[6 D1 API token + deploy token]
  A --> G[7 workers.dev subdomain +<br/>Access application, AUD into wrangler.jsonc]
  E --> H[8 GitHub environment production + secrets]
  F --> H
  G --> I[9 first deploy]
  H --> I
  I --> J[10 first-deploy verification]
  J --> K[11 first pipeline dispatch]
  K --> L[12 verify]
```

## 1. Log in to Cloudflare

```bash
pnpm -C worker exec wrangler login
pnpm -C worker exec wrangler whoami        # note the Account ID
```

## 2. R2 subscription checkout (manual, dashboard only)

R2 has to be enabled once per account. In the Cloudflare dashboard, open **R2 Object
Storage** and complete the subscription checkout.

R2 has a free tier (10 GB-month storage, 1,000,000 Class A and 10,000,000 Class B operations
per month; these are the limits config/budgets.yml is built around), but the checkout
**requires a payment method**. Whether to add one is the account owner's decision. The
pipeline stops uploading at 9.5 GB (docs/cost-management.md), but it cannot cap operations
billed outside its own runs.

## 3. Create the bucket

```bash
pnpm -C worker exec wrangler r2 bucket create gei-data
```

Keep the bucket private. Do not enable the public `r2.dev` URL or a custom domain: the
Worker reads it through its binding, and the pipeline uses the S3 API with a scoped token.

## 4. Create the D1 database and record its id

```bash
pnpm -C worker exec wrangler d1 create gei-metadata
```

Copy the printed `database_id` into worker/wrangler.jsonc, replacing the placeholder
`00000000-0000-0000-0000-000000000000` under `d1_databases`, then commit the change. The id
is an identifier, not a credential. `deploy.yml` refuses to deploy while the placeholder is
still there.

The migrations are applied by `deploy.yml`. To apply them by hand:

```bash
pnpm -C worker exec wrangler d1 migrations apply gei-metadata --remote
```

## 5. R2 API token, scoped to the bucket

In the dashboard: **R2 Object Storage → Manage API tokens → Create API token**.

- Permissions: **Object Read & Write**
- Specify bucket(s): **gei-data** only
- TTL: per your policy

Record the **Access Key ID** and **Secret Access Key**. They are shown once and become the
`R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY` secrets.

## 6. Cloudflare API tokens

Create two custom tokens under **My Profile → API Tokens → Create Token → Create Custom
Token**. Separate tokens keep the scheduled pipeline from holding deploy rights.

| Secret name | Used by | Permissions | Account resources |
|---|---|---|---|
| `CLOUDFLARE_API_TOKEN` | pipeline.yml: D1 HTTP API (`D1HttpExecutor`) | Account · D1 · Edit | Include · your account |
| `CLOUDFLARE_DEPLOY_API_TOKEN` | deploy.yml: `wrangler d1 migrations apply`, `wrangler deploy` | Account · Workers Scripts · Edit; Account · D1 · Edit | Include · your account |

If `wrangler deploy` reports a missing permission, add only the permission it names. Never
use the Global API Key.

## 7. workers.dev subdomain and Cloudflare Access

1. In **Workers & Pages**, set up the account's workers.dev subdomain if it does not exist
   yet. The Worker will be served at `https://gei.<subdomain>.workers.dev`.
   `preview_urls` is `false` in wrangler.jsonc, so no other hostname is exposed.
2. In **Zero Trust** (one.dash.cloudflare.com), choose a team name if you have none. Your
   team domain is `<team>.cloudflareaccess.com`.
3. **Access → Applications → Add an application → Self-hosted:**
   - Application domain: `gei.<subdomain>.workers.dev`, with no path, so both the SPA and
     `/api/*` are covered.
   - Policy: action **Allow**, include **Emails** `<you@example.com>` (or your group).
   - Save.
4. Open the application and copy its **Application Audience (AUD) Tag**.
5. Put both values into worker/wrangler.jsonc `vars` and commit:

   ```jsonc
   "ACCESS_TEAM_DOMAIN": "<team>.cloudflareaccess.com",  // bare hostname, no https://
   "ACCESS_AUD": "<application-audience-tag>"
   ```

   These are not secrets: the AUD is in every Access JWT. Keeping them in git keeps deploys
   reproducible. While either is empty, the Worker answers 500 `auth_not_configured`
   (fails closed), and `deploy.yml` refuses to deploy.

## 8. GitHub environment `production`, secrets and variables

```bash
REPO=<owner>/<repo>
gh api -X PUT "repos/$REPO/environments/production"

# Restrict the environment to the main branch
gh api -X PUT "repos/$REPO/environments/production" \
  -F 'deployment_branch_policy[protected_branches]=false' \
  -F 'deployment_branch_policy[custom_branch_policies]=true'
gh api -X POST "repos/$REPO/environments/production/deployment-branch-policies" -f name=main

# Secrets: gh prompts for each value, so nothing lands in shell history
gh secret set R2_ACCESS_KEY_ID            --env production --repo "$REPO"
gh secret set R2_SECRET_ACCESS_KEY        --env production --repo "$REPO"
gh secret set CLOUDFLARE_ACCOUNT_ID       --env production --repo "$REPO"
gh secret set D1_DATABASE_ID              --env production --repo "$REPO"
gh secret set CLOUDFLARE_API_TOKEN        --env production --repo "$REPO"   # D1 token (step 6)
gh secret set CLOUDFLARE_DEPLOY_API_TOKEN --env production --repo "$REPO"   # deploy token (step 6)

# Variables (optional)
gh variable set GEI_INITIAL_START   --env production --repo "$REPO" --body "<YYYY-MM-DDTHH>"
gh variable set GEI_RETENTION_APPLY --env production --repo "$REPO" --body "false"
```

| Name | Kind | Meaning |
|---|---|---|
| `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | secret | R2 S3 credentials (step 5). The account id is reused as `R2_ACCOUNT_ID`. |
| `CLOUDFLARE_ACCOUNT_ID` | secret | Account id from `wrangler whoami` |
| `D1_DATABASE_ID` | secret | Same id as in wrangler.jsonc (used by the Python D1 client) |
| `CLOUDFLARE_API_TOKEN` | secret | D1-only token for the pipeline |
| `CLOUDFLARE_DEPLOY_API_TOKEN` | secret | Workers + D1 token for deploy.yml |
| `GEI_INITIAL_START` | variable | First hour that scheduled runs consider when D1 has no archives yet. Without it, start with a backfill (step 11). |
| `GEI_RETENTION_APPLY` | variable | `true` makes scheduled runs apply retention. Anything else is a dry run (the default). |

These names match `.env.example` and `src/github_engineering_intelligence/config.py`.
`pipeline.yml` and `deploy.yml` skip with a notice while any of their secrets is missing.
Do not add required reviewers to `production`: scheduled pipeline runs would wait for an
approval.

## 9. First deploy

Merge to `main`. When `ci` succeeds, `deploy.yml` runs these steps:

1. applies the D1 migrations;
2. builds `web/dist`;
3. runs `wrangler deploy`.

To trigger it by hand, which runs CI first:

```bash
gh workflow run deploy.yml --ref main --repo "$REPO"
gh run watch --repo "$REPO"
```

## 10. First-deploy verification of R2 and D1 semantics

The R2 conditional PUTs and D1 batch atomicity have only been tested against stubs. Run
[operations-runbook.md#first-deploy-verification](operations-runbook.md#first-deploy-verification)
once, before the first real pipeline run.

## 11. First pipeline dispatch

Start with a dry run over a few recent hours that GH Archive has already published, then
run it for real:

```bash
gh workflow run pipeline.yml --ref main --repo "$REPO" \
  -f mode=backfill -f start=<YYYY-MM-DDT00> -f end=<YYYY-MM-DDT06> -f dry_run=true
gh workflow run pipeline.yml --ref main --repo "$REPO" \
  -f mode=backfill -f start=<YYYY-MM-DDT00> -f end=<YYYY-MM-DDT06>
```

Backfill at most 168 hours per dispatch (`max_archives_backfill`). After that, the
schedule (`17 */6 * * *`) continues from the earliest recorded hour and ingests up to 12
pending hours per run.

## 12. Verify

```bash
# Without an Access session the edge must not serve data: expect a redirect to the
# Access login (302/303), never 200 with JSON
curl -sI https://gei.<subdomain>.workers.dev/api/health

# Published pointer and recent runs
pnpm -C worker exec wrangler r2 object get gei-data/gold/current.json --remote --pipe
pnpm -C worker exec wrangler d1 execute gei-metadata --remote --command \
  "SELECT run_id, trigger, status, started_at, finished_at FROM pipeline_runs ORDER BY started_at DESC LIMIT 5"
```

Then open `https://gei.<subdomain>.workers.dev` in a browser, log in through Access and check
that:

- all 7 dashboards load;
- the freshness indicator shows the new snapshot version;
- the Pipeline dashboard lists the runs.

## Rollback

**Worker code:**

```bash
pnpm -C worker exec wrangler deployments list
pnpm -C worker exec wrangler rollback <version-id>
```

**Data (Gold snapshot):** repoint `gold/current.json` to a previous manifest. Snapshots are
immutable, so the previous one is intact as long as retention has not removed it (the
current manifest and the 3 before it are always kept).

```bash
# 1. Stop scheduled runs so they do not publish over the rollback, and wait until no
#    pipeline run is in progress
gh workflow disable pipeline.yml --repo "$REPO"
gh run list --workflow pipeline.yml --repo "$REPO" --limit 3

# 2. Pick the version to restore
pnpm -C worker exec wrangler d1 execute gei-metadata --remote --command \
  "SELECT version_id, status, created_at, published_at FROM gold_publications ORDER BY created_at DESC LIMIT 10"
V=<previous-version-id>

# 3. Write a pointer for it (format: docs/data-models.md) and upload it
pnpm -C worker exec wrangler r2 object get "gei-data/gold/snapshots/$V/manifest.json" --remote --file manifest.json
SHA=$(sha256sum manifest.json | cut -d' ' -f1)
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
printf '{"manifest_key":"gold/snapshots/%s/manifest.json","manifest_sha256":"%s","pointer_version":1,"published_at":"%s","version_id":"%s"}' \
  "$V" "$SHA" "$NOW" "$V" > current.json
pnpm -C worker exec wrangler r2 object put gei-data/gold/current.json --remote \
  --file current.json --content-type application/json
```

What happens after the repoint:

- The Worker serves the restored snapshot on the next request. It caches the pointer by
  ETag, so it picks up the new one immediately.
- The next pipeline run reconciles D1: the restored version becomes `published`.
- That run then plans relative to the restored snapshot, so dates changed since then are
  recomputed.

Re-enable the schedule with `gh workflow enable pipeline.yml` once the cause is fixed. Note
that manifests newer than the restored one are no longer in the current chain, so
retention can remove them after the 7-day grace period.
