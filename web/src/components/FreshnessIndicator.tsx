import { Clock } from 'lucide-react';
import { useHealth, useManifest } from '@/api/queries';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { formatAge, formatDate, formatDateTime } from '@/lib/format';

/** The scheduled pipeline runs every 6 h; a snapshot older than this is flagged as stale. */
export const STALE_AFTER_MS = 24 * 3_600_000;

export function FreshnessIndicator() {
  const manifest = useManifest();
  const health = useHealth();
  if (manifest.isPending) return <span className="text-xs text-muted-foreground" role="status">Checking snapshot…</span>;
  if (manifest.isError) {
    return <Badge variant="danger" data-testid="freshness">No snapshot available</Badge>;
  }
  const { created_at: createdAt, version_id: versionId, coverage } = manifest.data;
  // Age relative to when the manifest was fetched (keeps rendering pure).
  const ageMs = manifest.dataUpdatedAt - new Date(createdAt).getTime();
  const stale = ageMs > STALE_AFTER_MS;
  const degraded = health.data?.status === 'degraded';
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button type="button" className="flex items-center gap-2 rounded-sm text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" data-testid="freshness">
          <Clock className="size-3.5 text-muted-foreground" aria-hidden />
          <span>Data as of {formatDateTime(createdAt)}</span>
          {stale && <Badge variant="warning">Stale: {formatAge(createdAt, manifest.dataUpdatedAt)}</Badge>}
          {degraded && <Badge variant="danger">API degraded</Badge>}
        </button>
      </TooltipTrigger>
      <TooltipContent>
        Snapshot {versionId}. Latest complete week: {formatDate(coverage.latest_complete_week)} ({coverage.complete_weeks} complete
        {coverage.complete_weeks === 1 ? ' week' : ' weeks'}). Data is refreshed by the scheduled pipeline; this page never queries GitHub directly.
      </TooltipContent>
    </Tooltip>
  );
}
