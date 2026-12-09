import { useId } from 'react';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

export const ALL_CATEGORIES = '__all__';

/** Technology category filter (categories come from config/technology_rules.yml via the dataset). */
export function CategoryFilter({ categories, value, onChange }: {
  categories: readonly string[]; value: string; onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="text-xs text-muted-foreground">Category</label>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger id={id} className="h-8 w-48" aria-label="Category">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={ALL_CATEGORIES}>All categories</SelectItem>
          {categories.map((category) => <SelectItem key={category} value={category}>{category}</SelectItem>)}
        </SelectContent>
      </Select>
    </div>
  );
}
