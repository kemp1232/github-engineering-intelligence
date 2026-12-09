import { QueryClientProvider, type QueryClient } from '@tanstack/react-query';
import { TooltipProvider } from '@/components/ui/tooltip';
import { AppRoutes } from '@/routes';

/** Providers shared by the app and the component tests (the router is supplied by the caller). */
export function AppProviders({ client, children }: { client: QueryClient; children: React.ReactNode }) {
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>
  );
}

export function App({ client }: { client: QueryClient }) {
  return (
    <AppProviders client={client}>
      <AppRoutes />
    </AppProviders>
  );
}
