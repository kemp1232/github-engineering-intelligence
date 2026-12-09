// Formatting helpers. Every helper renders null/undefined/NaN as NOT_AVAILABLE, never as 0.

export const NOT_AVAILABLE = '—';

const integer = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 });

function isNumber(value: number | null | undefined): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function formatNumber(value: number | null | undefined): string {
  if (!isNumber(value)) return NOT_AVAILABLE;
  return Number.isInteger(value) ? integer.format(value) : decimal.format(value);
}

/** `value` is already a percentage (21.43 means 21.43 %). */
export function formatPercent(value: number | null | undefined, signed = false): string {
  if (!isNumber(value)) return NOT_AVAILABLE;
  const text = `${value.toFixed(1)}%`;
  return signed && value > 0 ? `+${text}` : text;
}

/** A 0..1 share rendered as a percentage. */
export function formatShare(value: number | null | undefined): string {
  return isNumber(value) ? formatPercent(value * 100) : NOT_AVAILABLE;
}

export function formatRatio(value: number | null | undefined): string {
  return isNumber(value) ? value.toFixed(2) : NOT_AVAILABLE;
}

export function formatScore(value: number | null | undefined): string {
  return isNumber(value) ? value.toFixed(1) : NOT_AVAILABLE;
}

/** Elapsed seconds as the two largest units, e.g. "1d 6h", "3h 12m", "45m", "< 1m". */
export function formatDuration(seconds: number | null | undefined): string {
  if (!isNumber(seconds) || seconds < 0) return NOT_AVAILABLE;
  if (seconds < 60) return '< 1m';
  const days = Math.floor(seconds / 86_400);
  const hours = Math.floor((seconds % 86_400) / 3_600);
  const minutes = Math.floor((seconds % 3_600) / 60);
  if (days > 0) return hours > 0 ? `${days}d ${hours}h` : `${days}d`;
  if (hours > 0) return minutes > 0 ? `${hours}h ${minutes}m` : `${hours}h`;
  return `${minutes}m`;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!isNumber(bytes) || bytes < 0) return NOT_AVAILABLE;
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${unit === 0 ? value : value.toFixed(value >= 100 ? 0 : 1)} ${units[unit] ?? 'B'}`;
}

const dateFormat = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
const dateTimeFormat = new Intl.DateTimeFormat('en-US', {
  month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC',
});

/** ISO date (YYYY-MM-DD, UTC) for display. */
export function formatDate(iso: string | null | undefined): string {
  if (iso === null || iso === undefined || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return NOT_AVAILABLE;
  const date = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? NOT_AVAILABLE : dateFormat.format(date);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (iso === null || iso === undefined) return NOT_AVAILABLE;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? NOT_AVAILABLE : `${dateTimeFormat.format(date)} UTC`;
}

/** Age between two instants, e.g. "3h ago". */
export function formatAge(fromIso: string, nowMs: number): string {
  const from = new Date(fromIso).getTime();
  if (Number.isNaN(from)) return NOT_AVAILABLE;
  const seconds = Math.max(0, (nowMs - from) / 1000);
  return seconds < 60 ? 'just now' : `${formatDuration(seconds)} ago`;
}

/** "huggingface/transformers" style labels are kept verbatim; long labels are truncated for charts. */
export function truncate(text: string, max = 28): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}
