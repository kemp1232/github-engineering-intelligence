import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { CsvExportButton } from '@/components/CsvExportButton';
import { EmptyState } from '@/components/StateViews';
import { Button } from '@/components/ui/button';
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { toCsv, type CsvValue } from '@/lib/csv';
import { cn } from '@/lib/utils';

export type SortValue = number | string | null | undefined;
export type SortDirection = 'asc' | 'desc';

export interface Column<T> {
  key: string;
  header: string;
  cell: (row: T) => ReactNode;
  /** Enables sorting on this column. Null values always sort last. */
  sortValue?: (row: T) => SortValue;
  /** CSV value; defaults to sortValue. Columns without either are left out of the export. */
  csv?: (row: T) => CsvValue;
  align?: 'left' | 'right';
  /** Short definition rendered as the header's title. */
  description?: string;
}

export interface DataTableProps<T> {
  columns: readonly Column<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  caption: string;
  pageSize?: number;
  initialSort?: { key: string; direction: SortDirection };
  /** When set, an "Export CSV" button downloads every (sorted) row, not only the current page. */
  exportFilename?: string;
  emptyTitle?: string;
  emptyMessage?: string;
  testId?: string;
}

export function compareSortValues(a: SortValue, b: SortValue, direction: SortDirection): number {
  const aMissing = a === null || a === undefined || (typeof a === 'number' && Number.isNaN(a));
  const bMissing = b === null || b === undefined || (typeof b === 'number' && Number.isNaN(b));
  if (aMissing || bMissing) return aMissing === bMissing ? 0 : aMissing ? 1 : -1;
  const order = typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b));
  return direction === 'asc' ? order : -order;
}

export function DataTable<T>({
  columns, rows, rowKey, caption, pageSize = 10, initialSort, exportFilename,
  emptyTitle = 'No rows', emptyMessage = 'Nothing was observed for this selection.', testId,
}: DataTableProps<T>) {
  const [sort, setSort] = useState(initialSort ?? null);
  const [page, setPage] = useState(0);

  const sortColumn = sort === null ? undefined : columns.find((column) => column.key === sort.key);
  const sorted = sortColumn?.sortValue === undefined || sort === null
    ? [...rows]
    : rows
      .map((row, index) => ({ row, index }))
      .sort((a, b) => {
        const pick = sortColumn.sortValue as (row: T) => SortValue;
        return compareSortValues(pick(a.row), pick(b.row), sort.direction) || a.index - b.index;
      })
      .map(({ row }) => row);

  const pageCount = Math.max(1, Math.ceil(sorted.length / pageSize));
  const current = Math.min(Math.max(page, 0), pageCount - 1);
  const visible = sorted.slice(current * pageSize, current * pageSize + pageSize);

  const toggleSort = (key: string) => {
    setSort((previous) => (previous?.key === key
      ? { key, direction: previous.direction === 'asc' ? 'desc' : 'asc' }
      : { key, direction: 'desc' }));
    setPage(0);
  };

  const exportColumns = columns
    .filter((column) => column.csv !== undefined || column.sortValue !== undefined)
    .map((column) => ({ header: column.header, value: (column.csv ?? column.sortValue) as (row: T) => CsvValue }));

  return (
    <div className="flex flex-col gap-2" data-testid={testId}>
      {exportFilename !== undefined && (
        <div className="flex justify-end">
          <CsvExportButton filename={exportFilename} disabled={rows.length === 0} build={() => toCsv(exportColumns, sorted)} />
        </div>
      )}
      {rows.length === 0 ? (
        <EmptyState title={emptyTitle} message={emptyMessage} />
      ) : (
        <>
          <Table>
            <TableCaption className="sr-only">{caption}</TableCaption>
            <TableHeader>
              <TableRow>
                {columns.map((column) => {
                  const active = sort?.key === column.key;
                  const ariaSort = active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none';
                  const Icon = !active ? ArrowUpDown : sort.direction === 'asc' ? ArrowUp : ArrowDown;
                  return (
                    <TableHead
                      key={column.key}
                      scope="col"
                      aria-sort={column.sortValue === undefined ? undefined : ariaSort}
                      title={column.description}
                      className={cn(column.align === 'right' && 'text-right')}
                    >
                      {column.sortValue === undefined ? column.header : (
                        <button
                          type="button"
                          onClick={() => toggleSort(column.key)}
                          className={cn('inline-flex items-center gap-1 rounded-sm hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', column.align === 'right' && 'flex-row-reverse')}
                        >
                          {column.header}
                          <Icon className="size-3" aria-hidden />
                        </button>
                      )}
                    </TableHead>
                  );
                })}
              </TableRow>
            </TableHeader>
            <TableBody>
              {visible.map((row) => (
                <TableRow key={rowKey(row)}>
                  {columns.map((column) => (
                    <TableCell key={column.key} className={cn(column.align === 'right' && 'text-right tabular-nums')}>
                      {column.cell(row)}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>
              {sorted.length} {sorted.length === 1 ? 'row' : 'rows'}
            </span>
            {pageCount > 1 && (
              <div className="flex items-center gap-2">
                <Button variant="outline" size="icon" aria-label="Previous page" disabled={current === 0} onClick={() => setPage(current - 1)}>
                  <ChevronLeft aria-hidden />
                </Button>
                <span aria-live="polite">Page {current + 1} of {pageCount}</span>
                <Button variant="outline" size="icon" aria-label="Next page" disabled={current >= pageCount - 1} onClick={() => setPage(current + 1)}>
                  <ChevronRight aria-hidden />
                </Button>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
