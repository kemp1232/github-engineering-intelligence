import { CartesianGrid, Legend, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { CoverageStatus, ISODate } from '@/api/types';
import { formatDate, formatNumber } from '@/lib/format';

export interface ChartSeries { key: string; label: string; color: string }

export type TimePoint = { date: ISODate; coverage?: CoverageStatus } & Record<string, number | null | string | undefined>;

export const CHART_COLORS = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)', 'var(--chart-6)', 'var(--chart-7)'] as const;

export function chartColor(index: number): string {
  return CHART_COLORS[index % CHART_COLORS.length] ?? 'currentColor';
}

/** Contiguous runs of days without complete coverage, shaded so partial values are not read as drops. */
export function incompleteSpans(points: readonly TimePoint[]): { from: ISODate; to: ISODate; status: CoverageStatus }[] {
  const spans: { from: ISODate; to: ISODate; status: CoverageStatus }[] = [];
  points.forEach((point, index) => {
    const status = point.coverage ?? 'complete';
    if (status === 'complete') return;
    const last = spans[spans.length - 1];
    const previous = points[index - 1];
    if (last !== undefined && previous !== undefined && last.to === previous.date && last.status === status) last.to = point.date;
    else spans.push({ from: point.date, to: point.date, status });
  });
  return spans;
}

function shortDate(value: unknown): string {
  return typeof value === 'string' ? value.slice(5) : '';
}

/**
 * Daily line chart. Null values are drawn as gaps (connectNulls=false), never as zero; days in weeks
 * without complete coverage are shaded.
 */
export function TimeSeriesChart({ data, series, title, height = 260 }: {
  data: readonly TimePoint[]; series: readonly ChartSeries[]; title: string; height?: number;
}) {
  const spans = incompleteSpans(data);
  return (
    <figure className="w-full" aria-label={title} data-testid="time-series-chart">
      <figcaption className="sr-only">
        {title}. {data.length} days. Gaps mean no data coverage.
      </figcaption>
      <ResponsiveContainer width="100%" height={height} initialDimension={{ width: 640, height }}>
        <LineChart data={[...data]} margin={{ top: 8, right: 16, bottom: 0, left: 0 }} accessibilityLayer>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
          <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 11 }} minTickGap={16} />
          <YAxis tick={{ fontSize: 11 }} width={48} allowDecimals={false} />
          {spans.map((span) => (
            <ReferenceArea
              key={`${span.from}-${span.status}`}
              x1={span.from}
              x2={span.to}
              fill={span.status === 'partial' ? '#f59e0b' : '#94a3b8'}
              fillOpacity={0.15}
              ifOverflow="extendDomain"
              label={{ value: span.status === 'partial' ? 'partial' : 'no coverage', position: 'insideTop', fontSize: 10 }}
            />
          ))}
          <Tooltip
            labelFormatter={(label) => formatDate(typeof label === 'string' ? label : null)}
            formatter={(value) => (typeof value === 'number' ? formatNumber(value) : 'no coverage')}
          />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {series.map((item) => (
            <Line
              key={item.key}
              type="monotone"
              dataKey={item.key}
              name={item.label}
              stroke={item.color}
              strokeWidth={2}
              dot={data.length <= 31 ? { r: 2 } : false}
              connectNulls={false}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </figure>
  );
}
