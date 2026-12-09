import type { ReactNode } from 'react';
import { Route, Routes } from 'react-router';
import { AppShell } from '@/components/layout/AppShell';
import { DASHBOARD_NAV, type DashboardId } from '@/navigation';
import { ContributorsPage } from '@/pages/Contributors';
import { NotFoundPage } from '@/pages/NotFound';
import { OverviewPage } from '@/pages/Overview';
import { PipelinePage } from '@/pages/Pipeline';
import { PullRequestsIssuesPage } from '@/pages/PullRequestsIssues';
import { RepositoryDetailPage } from '@/pages/RepositoryDetail';
import { RepositoryHealthPage } from '@/pages/RepositoryHealth';
import { TechnologyPage } from '@/pages/Technology';
import { TrainingPage } from '@/pages/Training';

const PAGES: Record<DashboardId, ReactNode> = {
  overview: <OverviewPage />,
  contributors: <ContributorsPage />,
  pull_requests_issues: <PullRequestsIssuesPage />,
  technology: <TechnologyPage />,
  repository_health: <RepositoryHealthPage />,
  training: <TrainingPage />,
  pipeline: <PipelinePage />,
};

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        {DASHBOARD_NAV.map((route) => (
          route.path === '/'
            ? <Route key={route.id} index element={PAGES[route.id]} />
            : <Route key={route.id} path={route.path.slice(1)} element={PAGES[route.id]} />
        ))}
        <Route path="repositories/:id" element={<RepositoryDetailPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
