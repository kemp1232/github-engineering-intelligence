import { NavLink } from 'react-router';
import { useFilterSearch } from '@/lib/hooks';
import { cn } from '@/lib/utils';
import { DASHBOARD_NAV } from '@/navigation';

export function Sidebar({ open, onNavigate }: { open: boolean; onNavigate: () => void }) {
  const search = useFilterSearch();
  return (
    <aside
      id="sidebar"
      className={cn(
        'fixed inset-y-0 left-0 z-30 w-60 shrink-0 border-r bg-card transition-transform md:static md:translate-x-0',
        open ? 'translate-x-0' : '-translate-x-full',
      )}
    >
      <div className="flex h-14 items-center border-b px-4">
        <span className="text-sm font-semibold">GitHub Engineering Intelligence</span>
      </div>
      <nav aria-label="Dashboards" className="flex flex-col gap-1 p-2">
        {DASHBOARD_NAV.map(({ path, label, icon: Icon }) => (
          <NavLink
            key={path}
            to={{ pathname: path, search }}
            end={path === '/'}
            onClick={onNavigate}
            className={({ isActive }) => cn(
              'flex items-center gap-2 rounded-md px-3 py-2 text-sm text-muted-foreground hover:bg-accent hover:text-accent-foreground',
              isActive && 'bg-accent font-medium text-accent-foreground',
            )}
          >
            <Icon className="size-4" aria-hidden />
            {label}
          </NavLink>
        ))}
      </nav>
      <p className="px-4 pt-4 text-xs leading-relaxed text-muted-foreground">
        Public GH Archive events only. Counts describe observed activity, not complete GitHub activity.
      </p>
    </aside>
  );
}
