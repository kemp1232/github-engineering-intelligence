// Dashboard dataset and API contracts. Source of truth for the web app (type-only imports).
// The dataset shapes are copied verbatim from docs/data-models.md ("Dashboard dataset contracts");
// keep both in sync. The API section below them is specific to the Worker.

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

// ---------------------------------------------------------------------------------------------
// Worker API (routes under /api/*)
// ---------------------------------------------------------------------------------------------

/** Every dataset name; 'repositories' is the search index behind /api/repositories. */
export const DATASET_NAMES: readonly DatasetName[] = [
  'overview', 'contributors', 'pull_requests_issues', 'technology',
  'repository_health', 'training', 'pipeline', 'repositories',
] as const;

/** The seven dashboard datasets served by GET /api/datasets/:name (allow-list). */
export type DashboardDatasetName = Exclude<DatasetName, 'repositories'>;
export const DASHBOARD_DATASET_NAMES: readonly DashboardDatasetName[] = [
  'overview', 'contributors', 'pull_requests_issues', 'technology',
  'repository_health', 'training', 'pipeline',
] as const;

/** Payload type per dashboard dataset, for typed clients. */
export interface DashboardDatasetMap {
  overview: OverviewData; contributors: ContributorsData; pull_requests_issues: PullRequestsIssuesData;
  technology: TechnologyData; repository_health: RepositoryHealthData; training: TrainingData;
  pipeline: PipelineData;
}
export type DashboardDatasetResponse<N extends DashboardDatasetName> = DatasetEnvelope<DashboardDatasetMap[N]>;

export type ApiErrorCode = 'invalid_parameter' | 'auth_required' | 'auth_invalid' | 'auth_not_configured'
  | 'not_found' | 'unknown_dataset' | 'method_not_allowed' | 'snapshot_unavailable' | 'internal';
export interface ApiError { error: { code: ApiErrorCode; message: string } }

export interface HealthResponse { status: 'ok' | 'degraded'; snapshot_version: string | null; checked_at: ISODateTime; }

export interface ManifestResponse { version_id: string; created_at: ISODateTime; strategy: string;
  data_range: { start: ISODate | null; end: ISODate | null };
  /** Dashboard datasets present in the current snapshot. */
  datasets: DashboardDatasetName[]; coverage: CoverageSummary; repositories_indexed: number; }

export interface RepositorySearchResponse { items: RepositoryIndexItem[]; next_cursor: string | null;
  total_matches: number; snapshot_version: string; }

/** GET /api/repositories/:id. Snapshot metadata plus the repository's detail from its shard. */
export interface RepositoryDetailResponse { schema_version: 1; snapshot_version: string; generated_at: ISODateTime;
  data_range: { start: ISODate | null; end: ISODate | null }; coverage: CoverageSummary; data: RepositoryDetail; }

export interface PipelineRunsResponse { runs: PipelineRun[] }
