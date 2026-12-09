import type { UseQueryResult } from '@tanstack/react-query';
import { AlertTriangle, CircleSlash, RefreshCw, ShieldAlert } from 'lucide-react';
import type { ReactNode } from 'react';
import { describeError } from '@/api/client';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';

export function LoadingState({ label }: { label: string }) {
  return (
    <div role="status" aria-live="polite" aria-busy="true" className="flex flex-col gap-3" data-testid="state-loading">
      <span className="text-sm text-muted-foreground">Loading {label}…</span>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24" />)}
      </div>
      <Skeleton className="h-64" />
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { title, message, code } = describeError(error);
  return (
    <Alert variant="destructive" role="alert" data-testid="state-error">
      <AlertTriangle aria-hidden />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        <p>{message}</p>
        <p className="mt-1 font-mono text-xs opacity-75">code: {code}</p>
        {onRetry !== undefined && (
          <Button variant="outline" size="sm" className="mt-2" onClick={onRetry}>
            <RefreshCw aria-hidden /> Retry
          </Button>
        )}
      </AlertDescription>
    </Alert>
  );
}

export function EmptyState({ title, message }: { title: string; message: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-1 rounded-lg border border-dashed p-6 text-center" data-testid="state-empty">
      <CircleSlash className="size-5 text-muted-foreground" aria-hidden />
      <p className="text-sm font-medium">{title}</p>
      <p className="text-xs text-muted-foreground">{message}</p>
    </div>
  );
}

/** Shown instead of a value or chart whose coverage or evidence requirements are not met. */
export function InsufficientCoverageState({ title = 'Insufficient coverage', message, children }: {
  title?: string; message: string; children?: ReactNode;
}) {
  return (
    <Alert variant="warning" data-testid="state-insufficient">
      <ShieldAlert aria-hidden />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        <p>{message}</p>
        {children}
      </AlertDescription>
    </Alert>
  );
}

/** Renders loading and error states for a query, then `children(data)` once it resolved. */
export function QueryView<T>({ query, label, children }: {
  query: UseQueryResult<T>; label: string; children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <LoadingState label={label} />;
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  return <>{children(query.data)}</>;
}
