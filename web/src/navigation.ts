import { Activity, BarChart3, Database, GitPullRequest, GraduationCap, HeartPulse, Users, type LucideIcon } from 'lucide-react';

export type DashboardId = 'overview' | 'contributors' | 'pull_requests_issues' | 'technology' | 'repository_health' | 'training' | 'pipeline';

export interface DashboardNav { id: DashboardId; path: string; label: string; icon: LucideIcon; usesDateRange: boolean }

/** The seven dashboards, in sidebar order. */
export const DASHBOARD_NAV: readonly DashboardNav[] = [
  { id: 'overview', path: '/', label: 'Overview', icon: Activity, usesDateRange: true },
  { id: 'contributors', path: '/contributors', label: 'Contributors', icon: Users, usesDateRange: true },
  { id: 'pull_requests_issues', path: '/pull-requests-issues', label: 'PRs & Issues', icon: GitPullRequest, usesDateRange: true },
  { id: 'technology', path: '/technology', label: 'Emerging Technology', icon: BarChart3, usesDateRange: true },
  { id: 'repository_health', path: '/repository-health', label: 'Repository Health', icon: HeartPulse, usesDateRange: false },
  { id: 'training', path: '/training', label: 'Training Intelligence', icon: GraduationCap, usesDateRange: false },
  { id: 'pipeline', path: '/pipeline', label: 'Pipeline & Data Quality', icon: Database, usesDateRange: false },
];
