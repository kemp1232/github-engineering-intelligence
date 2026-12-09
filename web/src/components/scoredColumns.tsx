import { Link } from 'react-router';
import type { ScoredRepository } from '@/api/types';
import type { Column } from '@/components/DataTable';
import { EvidenceBadge } from '@/components/labels';
import { formatNumber, formatPercent, formatRatio, formatScore, formatShare } from '@/lib/format';

/** Columns for repository health rows; score is shown only with sufficient evidence. */
export function healthColumns(search: string): Column<ScoredRepository>[] {
  return [
    { key: 'repository', header: 'Repository', sortValue: (r) => r.repository, cell: (r) => (
      <Link className="font-medium text-primary underline-offset-2 hover:underline" to={`/repositories/${String(r.repo_id)}${search}`}>{r.repository}</Link>
    ) },
    { key: 'category', header: 'Category', cell: (r) => r.category, sortValue: (r) => r.category },
    { key: 'status', header: 'Evidence', cell: (r) => <EvidenceBadge status={r.status} />, sortValue: (r) => r.status },
    { key: 'score', header: 'Health score', cell: (r) => <span className="font-semibold" data-testid="health-score">{formatScore(r.score)}</span>,
      sortValue: (r) => r.score, align: 'right', description: 'Null when evidence is insufficient.' },
    { key: 'merge_ratio', header: 'Merge ratio', cell: (r) => formatRatio(r.components.merge_ratio), sortValue: (r) => r.components.merge_ratio, align: 'right' },
    { key: 'review_intensity', header: 'Review intensity', cell: (r) => formatRatio(r.components.review_intensity), sortValue: (r) => r.components.review_intensity, align: 'right' },
    { key: 'issue_closure_ratio', header: 'Issue closure', cell: (r) => formatRatio(r.components.issue_closure_ratio), sortValue: (r) => r.components.issue_closure_ratio, align: 'right' },
    { key: 'contributor_breadth', header: 'Contributor breadth', cell: (r) => formatNumber(r.components.contributor_breadth), sortValue: (r) => r.components.contributor_breadth, align: 'right' },
    { key: 'human_share', header: 'Non-bot share', cell: (r) => formatShare(r.components.human_share), sortValue: (r) => r.components.human_share, align: 'right',
      description: "Share of events by actors not detected as bots ('[bot]' heuristic)." },
    { key: 'top_contributor_share', header: 'Concentration', cell: (r) => formatShare(r.components.top_contributor_share), sortValue: (r) => r.components.top_contributor_share, align: 'right',
      description: 'Share of qualifying contributions by the most active contributor (context, not in the score).' },
    { key: 'activity_growth_pct', header: 'Activity growth', cell: (r) => formatPercent(r.components.activity_growth_pct, true), sortValue: (r) => r.components.activity_growth_pct, align: 'right',
      description: 'Context, not in the score.' },
    { key: 'active_week_ratio', header: 'Active weeks', cell: (r) => formatShare(r.components.active_week_ratio), sortValue: (r) => r.components.active_week_ratio, align: 'right',
      description: 'Context, not in the score.' },
    { key: 'sample', header: 'Sample', sortValue: (r) => r.sample.events, cell: (r) => (
      <span className="text-xs text-muted-foreground">
        {r.sample.complete_weeks} complete wk · {formatNumber(r.sample.events)} events · {formatNumber(r.sample.prs_opened)} PRs · {formatNumber(r.sample.issues_opened)} issues
      </span>
    ) },
    { key: 'reasons', header: 'Reasons', cell: (r) => <span className="text-xs text-muted-foreground">{r.reasons.join('; ') || '—'}</span>, csv: (r) => r.reasons.join('; ') },
  ];
}
