import { Menu } from 'lucide-react';
import { useLocation } from 'react-router';
import { useManifest } from '@/api/queries';
import { DateRangeFilter } from '@/components/DateRangeFilter';
import { FreshnessIndicator } from '@/components/FreshnessIndicator';
import { RepoSearch } from '@/components/RepoSearch';
import { Button } from '@/components/ui/button';
import { DASHBOARD_NAV } from '@/navigation';

export function Header({ onToggleSidebar, sidebarOpen }: { onToggleSidebar: () => void; sidebarOpen: boolean }) {
  const manifest = useManifest();
  const { pathname } = useLocation();
  const dashboard = DASHBOARD_NAV.find((route) => route.path === pathname);
  const showRange = (dashboard?.usesDateRange ?? false) || pathname.startsWith('/repositories/');
  return (
    <header className="sticky top-0 z-20 flex flex-col gap-2 border-b bg-background/95 px-4 py-2 backdrop-blur">
      <div className="flex min-h-10 items-center gap-3">
        <Button variant="ghost" size="icon" className="md:hidden" aria-label="Toggle navigation" aria-expanded={sidebarOpen} aria-controls="sidebar" onClick={onToggleSidebar}>
          <Menu aria-hidden />
        </Button>
        <RepoSearch />
        <div className="ml-auto">
          <FreshnessIndicator />
        </div>
      </div>
      {showRange && manifest.data !== undefined && <DateRangeFilter dataRange={manifest.data.data_range} />}
    </header>
  );
}
