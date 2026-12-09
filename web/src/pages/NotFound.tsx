import { Link } from 'react-router';
import { Page, PageHeader } from '@/components/Page';
import { Button } from '@/components/ui/button';

export function NotFoundPage() {
  return (
    <Page>
      <PageHeader title="Page not found" description="This address does not match any dashboard." />
      <div>
        <Button asChild variant="outline"><Link to="/">Go to the overview</Link></Button>
      </div>
    </Page>
  );
}
