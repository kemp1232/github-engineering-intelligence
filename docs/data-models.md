# Data models

This page covers the Gold snapshot layout and the dashboard dataset contracts. Silver
columns, D1 tables and object keys are defined in `src/github_engineering_intelligence/silver/schema.py`,
`migrations/d1/0001_initial.sql` and `src/github_engineering_intelligence/storage/keys.py`.

## Gold snapshot

A published snapshot is immutable and content-addressed:

- `gold/current.json`: the pointer. It holds `{pointer_version: 1, version_id, manifest_key,
  manifest_sha256, published_at}` and is only replaced by compare-and-swap (`If-Match`, or
  `If-None-Match: *` for the first publication).
- `gold/snapshots/<version_id>/manifest.json`: the manifest (`manifest_version` 1), with the
  source Silver partitions, affected dates, model and coverage fingerprints, a
  `content_digest` used for no-op detection, the state references per month, every dataset
  reference (`{key, format, sha256, size_bytes, row_count, schema}`), the repository detail
  shards, check results and the coverage summary.
- `gold/objects/<dataset>/<sha256>.<parquet|json>`: objects. A key never changes content.

Readers resolve `current.json`, then the manifest (sha256-checked), then objects. A reader
therefore always sees exactly one snapshot, even while a new one is being published.

Gold state (Parquet per month, `gold/objects/state_*`): `repository_daily`,
`contributor_daily`, `lifecycle_events` and `event_type_daily`. Each incremental refresh
recomputes only the affected dates from Silver and keeps every other state row.

The golden snapshot in `fixtures/snapshot/` mirrors these keys. It is generated from the
synthetic fixture (two complete weeks starting 2026-11-02 and a 36-hour partial week) with
`gei export-fixture-snapshot --out fixtures/snapshot` and is byte-for-byte reproducible.

## Dashboard dataset contracts

These shapes are frozen. `worker/src/contracts.ts` (run R3) must copy them verbatim, and the
web app imports them as types only. JSON is serialized with sorted keys, compact separators
and floats rounded to 2 decimals. NaN is never written. A value that cannot be measured, or
whose coverage or evidence is insufficient, is `null` and never `0`.

```ts
export type ISODate = string;          // YYYY-MM-DD (UTC)
export type ISODateTime = string;      // YYYY-MM-DDTHH:MM:SSZ
export type CoverageStatus = 'complete' | 'partial' | 'missing';
export type EvidenceStatus = 'ok' | 'insufficient_evidence';
export type DatasetName = 'overview' | 'contributors' | 'pull_requests_issues' | 'technology'
  | 'repository_health' | 'training' | 'pipeline' | 'repositories';

export interface WeekCoverage { week_start: ISODate; expected_hours: 168; ingested_hours: number;
  transformed_hours: number; verified_hours: number; verified_pct: number; status: CoverageStatus; }
export interface CoverageSummary { complete_weeks: number; latest_complete_week: ISODate | null;
  weeks: WeekCoverage[]; }
export interface MetricDefinition { label: string; description: string; unit: string; }

export interface DatasetEnvelope<T> {
  schema_version: 1; dataset: DatasetName; snapshot_version: string; generated_at: ISODateTime;
  data_range: { start: ISODate | null; end: ISODate | null }; coverage: CoverageSummary;
  definitions: Record<string, MetricDefinition>; notes: string[]; data: T;
}

// overview
export interface OverviewDay { date: ISODate; total_events: number; active_repositories: number;
  active_actors: number; active_human_actors: number; bot_events: number; prs_opened: number;
  prs_merged: number; issues_opened: number; issues_closed: number; stars: number; forks: number;
  releases: number; }
export interface OverviewData { daily: OverviewDay[]; event_types: { event_type: string; events: number }[]; }

// contributors
export interface ContributorWeek { week_start: ISODate; coverage_status: CoverageStatus;
  active_contributors: number; previous_contributors: number; retained_contributors: number;
  retention_pct: number | null; growth_pct: number | null;
  reporting_status: 'insufficient_coverage' | 'no_previous_contributors' | 'coverage_eligible'; }
export interface ContributorDay { date: ISODate; qualifying_contributors: number; bot_actors: number;
  qualifying_contribution_events: number; }
export interface TopContributor { actor_id: number; actor: string; qualifying_contribution_events: number;
  active_days: number; repositories: number; }
export interface ContributorsData { daily: ContributorDay[]; weekly: ContributorWeek[];
  top: TopContributor[] /* <= dashboard.top_contributors (100) */; }

// pull_requests_issues
export interface PrIssueDay { date: ISODate; prs_opened: number; prs_merged: number;
  pr_closed_events: number; pr_reopened_events: number; issues_opened: number;
  issue_closure_events: number; issue_reopened_events: number; pr_review_events: number;
  issue_comments: number; }
export interface DurationSummary { measurable: number; not_measurable: Record<string, number>;
  p50_seconds: number | null; p90_seconds: number | null;
  buckets: { label: string; min_seconds: number; max_seconds: number | null; count: number }[]; }
export interface PullRequestsIssuesData { daily: PrIssueDay[];
  pr_status: Record<'merged' | 'closed' | 'open_observed' | 'unknown', number>;
  issue_status: Record<'closed' | 'open_observed' | 'unknown', number>;
  pr_merge_duration: DurationSummary; issue_resolution_duration: DurationSummary; }

// shared by technology.trending and training (momentum candidates)
export interface WindowWeek { week_start: ISODate; status: CoverageStatus; verified_pct: number; }
export interface MomentumEvidence {
  contributors_recent_avg: number | null; contributors_earlier_avg: number | null;
  contributor_growth_pct: number | null;
  contributions_recent_avg: number | null; contributions_earlier_avg: number | null;
  contribution_growth_pct: number | null;
  star_trend_pct: number | null; fork_trend_pct: number | null; pr_activity_growth_pct: number | null;
  activity_consistency: number | null;   // share of complete evaluation weeks with qualifying contributions, 0..1
  sustained_momentum: number | null;     // share of consecutive complete-week steps where qualifying
                                         // contributions were > 0 and did not decline, 0..1
}
export interface MomentumSample { complete_weeks: number; qualifying_contributors: number;
  qualifying_contribution_events: number; prs_opened: number; stars: number; forks: number; }
export interface MomentumSignal { candidate_type: 'repository' | 'technology'; candidate_id: string;
  repo_id: number | null; label: string; category: string; status: EvidenceStatus;
  evidence: MomentumEvidence; sample: MomentumSample; supporting_weeks: ISODate[]; }

// technology
export interface TechnologyCategory { category: string; repositories: number; events: number;
  contributors: number; share_pct: number; }
export interface TechnologyDay { date: ISODate; category: string; events: number; active_repositories: number; }
export interface TechnologyData { rules_version: string; unclassified_label: 'other';
  categories: TechnologyCategory[]; daily: TechnologyDay[];
  trending: { categories: MomentumSignal[]; repositories: MomentumSignal[] }; }

// repository_health
export interface ScoredRepository { repo_id: number; repository: string; category: string;
  status: EvidenceStatus; score: number | null /* 0..100, null unless status 'ok' */;
  components: { merge_ratio: number | null; review_intensity: number | null;
    issue_closure_ratio: number | null; contributor_breadth: number | null; human_share: number | null;
    top_contributor_share: number | null; activity_growth_pct: number | null;
    active_week_ratio: number | null };
  sample: { complete_weeks: number; events: number; prs_opened: number; issues_opened: number };
  reasons: string[]; }
export interface RepositoryHealthData { window_weeks: number; window: WindowWeek[];
  thresholds: { min_complete_weeks: number; min_events: number; min_prs_opened: number };
  weights: { merge_ratio: number; review_intensity: number; issue_closure_ratio: number;
    contributor_breadth: number; human_share: number };
  caps: { review_intensity: number; contributor_breadth: number };
  repositories: ScoredRepository[]; }

// training: momentum-based candidates (Q2 override). Repositories and technology
// categories worth learning now, ranked by evidenced growth over complete weeks only.
export interface TrainingCandidate extends MomentumSignal {
  score: number | null;   // 0..100; null when status is 'insufficient_evidence'
  rank: number | null;    // 1..n among 'ok' candidates of the same candidate_type
  components: { contributor_growth: number | null; contribution_growth: number | null;
    star_trend: number | null; fork_trend: number | null; pr_activity_growth: number | null;
    activity_consistency: number | null; sustained_momentum: number | null };  // normalized 0..1
  coverage: { window_weeks: number; complete_weeks: number; partial_weeks: number; missing_weeks: number };
  eligibility: { meets_complete_weeks: boolean; meets_contributors: boolean;
    meets_contributions: boolean; eligible: boolean };
  reasons: string[];
}
export interface TrainingData { window_weeks: number; window: WindowWeek[]; evaluation_weeks: ISODate[];
  thresholds: { min_complete_weeks: number; min_qualifying_contributors: number;
    min_qualifying_contribution_events: number; growth_cap_pct: number };
  weights: { contributor_growth: number; contribution_growth: number; star_trend: number;
    fork_trend: number; pr_activity_growth: number; activity_consistency: number;
    sustained_momentum: number };
  caveat: string;
  repositories: TrainingCandidate[] /* <= training.top_n */;
  technologies: TrainingCandidate[]; }

// pipeline (snapshot time; live runs come from /api/pipeline/runs)
export interface LayerUsage { objects: number; bytes: number; }
export interface PipelineData {
  snapshot: { version_id: string; created_at: ISODateTime; strategy: string; model_fingerprint: string;
    affected_dates: ISODate[] };
  layers: { bronze: LayerUsage; silver: LayerUsage; gold: LayerUsage };
  quality: { raw: number; valid: number; quarantined: number; duplicates: number;
    by_reason: Record<string, number> };
  budgets: { r2_bytes_used: number; r2_warn_bytes: number; r2_hard_bytes: number;
    level: 'ok' | 'warn' | 'hard_stop' };
  dbt: { passed: number; failed: number; warned: number };
  archives: { success: number; missing: number; failed: number; processing: number }; }
export interface PipelineRun { run_id: string; trigger: string; status: string; started_at: ISODateTime;
  finished_at: ISODateTime | null; stats: Record<string, unknown>; error: string | null; }

// repositories index (dataset 'repositories': bounded top-N by events in the window)
export interface RepositoryIndexItem { repo_id: number; repository: string; owner: string | null;
  category: string; total_events: number; active_days: number; last_active_date: ISODate; shard: number; }
export interface RepositoryIndexData { items: RepositoryIndexItem[]; total_repositories_seen: number;
  limit_applied: number; shard_count: number; }

// repository detail shard object (manifest repo_shards.objects[shard]; not a dataset)
export interface RepositoryShard { schema_version: 1; shard: number; snapshot_version: string;
  generated_at: ISODateTime; repositories: Record<string /* repo_id */, RepositoryDetail>; }
export interface RepositoryDetail { repo_id: number; repository: string; owner: string | null; category: string;
  daily: Omit<OverviewDay, 'active_repositories'>[]; weekly_retention: ContributorWeek[];
  pr_summary: PullRequestsIssuesData['pr_status'] & { merge_p50_seconds: number | null };
  issue_summary: PullRequestsIssuesData['issue_status'] & { resolution_p50_seconds: number | null };
  health: ScoredRepository | null; top_contributors: TopContributor[] /* <= 20 */; }
```

Differences from the R1 plan draft (section 3.7), applied in R2:

- `training` follows the Q2 override. It holds momentum candidates for repositories and
  technology categories, with evidence, supporting weeks, coverage, eligibility and
  `insufficient_evidence` with `score: null`. It replaces the "learning example" ranking.
- `RepositoryIndexItem.org` and `RepositoryDetail.org` are renamed to `owner` (the owner
  segment of `owner/name`), because GH Archive org data is missing for user-owned repositories.
- `WeekCoverage` adds `ingested_hours` and `transformed_hours`.
- `technology` adds `trending`, `repository_health` adds `window` and `caps`, and the
  repository index adds `shard_count`.

Size bounds (`config/budgets.yml` `dashboard`) are checked before publishing: window_days 90,
top_contributors 100, repo_index_top_n 5000, repo_shards 64 and max_payload_bytes 2,000,000.
