import { Link } from 'react-router';
import type { MomentumSignal } from '@/api/types';
import type { Column } from '@/components/DataTable';
import { EvidenceBadge } from '@/components/labels';
import { formatDate, formatNumber, formatPercent, formatShare } from '@/lib/format';

function CandidateLabel({ signal, search }: { signal: MomentumSignal; search: string }) {
  if (signal.candidate_type === 'repository' && signal.repo_id !== null) {
    return <Link className="font-medium text-primary underline-offset-2 hover:underline" to={`/repositories/${String(signal.repo_id)}${search}`}>{signal.label}</Link>;
  }
  return <span className="font-medium">{signal.label}</span>;
}

/** Descriptive momentum columns shared by the technology (trending) and training tables. */
export function momentumColumns<T extends MomentumSignal>(search: string): Column<T>[] {
  return [
    { key: 'label', header: 'Candidate', cell: (r) => <CandidateLabel signal={r} search={search} />, sortValue: (r) => r.label },
    { key: 'category', header: 'Category', cell: (r) => r.category, sortValue: (r) => r.category },
    { key: 'status', header: 'Evidence', cell: (r) => <EvidenceBadge status={r.status} />, sortValue: (r) => r.status },
    { key: 'contributor_growth_pct', header: 'Contributor growth', cell: (r) => formatPercent(r.evidence.contributor_growth_pct, true),
      sortValue: (r) => r.evidence.contributor_growth_pct, align: 'right', description: 'Recent vs earlier half of complete weeks, average weekly qualifying contributors.' },
    { key: 'contribution_growth_pct', header: 'Contribution growth', cell: (r) => formatPercent(r.evidence.contribution_growth_pct, true),
      sortValue: (r) => r.evidence.contribution_growth_pct, align: 'right' },
    { key: 'star_trend_pct', header: 'Observed star acquisition trend', cell: (r) => formatPercent(r.evidence.star_trend_pct, true),
      sortValue: (r) => r.evidence.star_trend_pct, align: 'right', description: 'Change in observed WatchEvent (star) acquisition; a proxy for interest.' },
    { key: 'fork_trend_pct', header: 'Fork trend', cell: (r) => formatPercent(r.evidence.fork_trend_pct, true), sortValue: (r) => r.evidence.fork_trend_pct, align: 'right' },
    { key: 'pr_activity_growth_pct', header: 'PR activity growth', cell: (r) => formatPercent(r.evidence.pr_activity_growth_pct, true),
      sortValue: (r) => r.evidence.pr_activity_growth_pct, align: 'right' },
    { key: 'activity_consistency', header: 'Consistency', cell: (r) => formatShare(r.evidence.activity_consistency), sortValue: (r) => r.evidence.activity_consistency, align: 'right',
      description: 'Share of complete evaluation weeks with qualifying contributions.' },
    { key: 'sustained_momentum', header: 'Sustained momentum', cell: (r) => formatShare(r.evidence.sustained_momentum), sortValue: (r) => r.evidence.sustained_momentum, align: 'right',
      description: 'Share of consecutive complete-week steps where qualifying contributions were > 0 and did not decline.' },
    { key: 'sample', header: 'Sample', cell: (r) => (
      <span className="text-xs text-muted-foreground">
        {formatNumber(r.sample.qualifying_contributors)} contributors · {formatNumber(r.sample.qualifying_contribution_events)} contributions · {r.sample.complete_weeks} complete wk
      </span>
    ), sortValue: (r) => r.sample.qualifying_contribution_events, csv: (r) => r.sample.qualifying_contribution_events },
    { key: 'supporting_weeks', header: 'Supporting weeks', cell: (r) => (
      <span className="text-xs text-muted-foreground">{r.supporting_weeks.map((week) => formatDate(week)).join(', ') || '—'}</span>
    ), csv: (r) => r.supporting_weeks.join(' ') },
  ];
}
