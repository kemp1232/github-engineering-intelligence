import type { ContributorWeek, EvidenceStatus } from '@/api/types';
import { Badge } from '@/components/ui/badge';

export const REPORTING_STATUS_LABEL: Record<ContributorWeek['reporting_status'], string> = {
  coverage_eligible: 'Reported',
  insufficient_coverage: 'Insufficient coverage',
  no_previous_contributors: 'No previous contributors',
};

export function ReportingStatusBadge({ status }: { status: ContributorWeek['reporting_status'] }) {
  const variant = status === 'coverage_eligible' ? 'success' : status === 'insufficient_coverage' ? 'warning' : 'muted';
  return <Badge variant={variant}>{REPORTING_STATUS_LABEL[status]}</Badge>;
}

export function EvidenceBadge({ status }: { status: EvidenceStatus }) {
  return status === 'ok'
    ? <Badge variant="success" data-testid="evidence-badge" data-status={status}>Sufficient evidence</Badge>
    : <Badge variant="warning" data-testid="evidence-badge" data-status={status}>Insufficient evidence</Badge>;
}

/** Bot detection wording used wherever bots are mentioned. */
export const BOT_HEURISTIC_NOTE = "Bot detection is a heuristic: logins ending in '[bot]' are treated as bots. Bots that do not use the suffix are counted as non-bot actors.";
export const NEWLY_OBSERVED_NOTE = 'A contributor first seen in this snapshot window is newly observed in GH Archive, not necessarily a new GitHub user.';
export const ENGAGEMENT_NOTE = 'Stars and forks are engagement signals: a proxy for interest, not proof of adoption or production use.';
export const TRAINING_CAVEAT_TITLE = 'Requires business relevance assessment';
