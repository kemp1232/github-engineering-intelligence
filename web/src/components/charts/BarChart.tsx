import { Bar, BarChart as RechartsBarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { formatNumber, truncate } from '@/lib/format';
import type { ChartSeries } from './TimeSeriesChart';

export type BarDatum = Record<string, string | number | null>;

/** Categorical bar chart. `layout="vertical"` draws horizontal bars for long category labels. */
export function BarChart({ data, categoryKey, series, title, layout = 'horizontal', height = 260, valueFormatter = formatNumber }: {
  data: readonly BarDatum[];
  categoryKey: string;
  series: readonly ChartSeries[];
  title: string;
  layout?: 'horizontal' | 'vertical';
  height?: number;
  valueFormatter?: (value: number) => string;
}) {
  const vertical = layout === 'vertical';
  return (
    <figure className="w-full" aria-label={title} data-testid="bar-chart">
      <figcaption className="sr-only">{title}</figcaption>
      <ResponsiveContainer width="100%" height={height} initialDimension={{ width: 640, height }}>
        <RechartsBarChart data={[...data]} layout={layout} margin={{ top: 8, right: 16, bottom: 0, left: 0 }} accessibilityLayer>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
          {vertical ? (
            <>
              <XAxis type="number" tick={{ fontSize: 11 }} />
              <YAxis type="category" dataKey={categoryKey} width={150} tick={{ fontSize: 11 }} tickFormatter={(value: unknown) => truncate(String(value), 24)} />
            </>
          ) : (
            <>
              <XAxis dataKey={categoryKey} tick={{ fontSize: 11 }} tickFormatter={(value: unknown) => truncate(String(value), 14)} />
              <YAxis tick={{ fontSize: 11 }} width={48} />
            </>
          )}
          <Tooltip formatter={(value) => (typeof value === 'number' ? valueFormatter(value) : 'not available')} />
          {series.length > 1 && <Legend wrapperStyle={{ fontSize: 12 }} />}
          {series.map((item) => (
            <Bar key={item.key} dataKey={item.key} name={item.label} fill={item.color} isAnimationActive={false} />
          ))}
        </RechartsBarChart>
      </ResponsiveContainer>
    </figure>
  );
}
