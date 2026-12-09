import { Loader2, Search } from 'lucide-react';
import { useId, useState, type KeyboardEvent } from 'react';
import { useNavigate } from 'react-router';
import { describeError } from '@/api/client';
import { SEARCH_MAX_QUERY, useRepositorySearch } from '@/api/queries';
import { Input } from '@/components/ui/input';
import { formatNumber } from '@/lib/format';
import { useDebouncedValue, useFilterSearch } from '@/lib/hooks';
import { cn } from '@/lib/utils';

export const SEARCH_DEBOUNCE_MS = 250;
const RESULT_LIMIT = 8;

/** Repository search (combobox) over the bounded repository index; selecting opens the detail page. */
export function RepoSearch() {
  const [text, setText] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const query = useDebouncedValue(text.trim(), SEARCH_DEBOUNCE_MS);
  const search = useRepositorySearch(query, RESULT_LIMIT);
  const navigate = useNavigate();
  const filterSearch = useFilterSearch();
  const listId = useId();

  const items = query === '' ? [] : search.data?.items ?? [];
  const showList = open && query !== '';

  const select = (repoId: number) => {
    setOpen(false);
    setText('');
    setActive(-1);
    void navigate(`/repositories/${String(repoId)}${filterSearch}`);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setOpen(true);
      setActive((index) => (items.length === 0 ? -1 : (index + 1) % items.length));
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive((index) => (items.length === 0 ? -1 : index <= 0 ? items.length - 1 : index - 1));
    } else if (event.key === 'Enter') {
      const item = items[active] ?? (items.length === 1 ? items[0] : undefined);
      if (item !== undefined) {
        event.preventDefault();
        select(item.repo_id);
      }
    } else if (event.key === 'Escape') {
      setOpen(false);
      setActive(-1);
    }
  };

  const activeItem = items[active];
  return (
    <div className="relative w-full max-w-sm">
      <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
      <Input
        role="combobox"
        aria-label="Search repositories"
        aria-expanded={showList}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={showList && activeItem !== undefined ? `${listId}-${String(activeItem.repo_id)}` : undefined}
        placeholder="Search repositories…"
        className="h-8 pl-8"
        maxLength={SEARCH_MAX_QUERY}
        value={text}
        onChange={(event) => { setText(event.target.value); setOpen(true); setActive(-1); }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={onKeyDown}
      />
      {showList && (
        <div className="absolute z-40 mt-1 w-full rounded-md border bg-card shadow-lg">
          {search.isFetching && items.length === 0 && (
            <p className="flex items-center gap-2 p-3 text-xs text-muted-foreground" role="status">
              <Loader2 className="size-3 animate-spin" aria-hidden /> Searching…
            </p>
          )}
          {search.isError && <p className="p-3 text-xs text-red-700" role="alert">{describeError(search.error).message}</p>}
          {!search.isFetching && search.isSuccess && items.length === 0 && (
            <p className="p-3 text-xs text-muted-foreground" role="status">No indexed repository matches “{query}”.</p>
          )}
          <ul id={listId} role="listbox" aria-label="Repository results" className={cn(items.length === 0 && 'hidden')}>
            {items.map((item, index) => (
              <li
                key={item.repo_id}
                id={`${listId}-${String(item.repo_id)}`}
                role="option"
                aria-selected={index === active}
                className={cn('flex cursor-pointer items-center justify-between gap-2 px-3 py-2 text-sm', index === active && 'bg-accent')}
                onMouseDown={(event) => { event.preventDefault(); select(item.repo_id); }}
                onMouseEnter={() => setActive(index)}
              >
                <span className="truncate">{item.repository}</span>
                <span className="shrink-0 text-xs text-muted-foreground">{formatNumber(item.total_events)} events</span>
              </li>
            ))}
          </ul>
          {search.data !== undefined && search.data.total_matches > items.length && items.length > 0 && (
            <p className="border-t px-3 py-1.5 text-xs text-muted-foreground">
              Showing {items.length} of {formatNumber(search.data.total_matches)} matches; refine the search.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
