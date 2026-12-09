import { Download } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { downloadCsv } from '@/lib/csv';

export function CsvExportButton({ filename, build, disabled = false, label = 'Export CSV' }: {
  filename: string;
  /** Builds the CSV text on click (rows are guarded against formula injection in lib/csv). */
  build: () => string;
  disabled?: boolean;
  label?: string;
}) {
  return (
    <Button variant="outline" size="sm" disabled={disabled} onClick={() => downloadCsv(filename, build())} aria-label={`${label}: ${filename}`}>
      <Download aria-hidden /> {label}
    </Button>
  );
}
