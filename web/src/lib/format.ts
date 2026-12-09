/*
 * Kind: library (pure functions)
 * Purpose: display formatting only. The UI never calculates planning numbers; it only turns numbers from the API into text.
 * Used by: screens, tables, diff table.
 */

export const EMPTY = '—';

export function isNumber(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

/** 1234567.4 -> "1,234,567". Null and non-numbers show an em dash. Never prints "-0". */
export function formatNumber(v: unknown, digits = 0): string {
  if (!isNumber(v)) return EMPTY;
  const factor = 10 ** digits;
  const rounded = Math.round(v * factor) / factor;
  const safe = Object.is(rounded, -0) ? 0 : rounded;
  return safe.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function formatPercent(v: unknown, digits = 2): string {
  return isNumber(v) ? `${formatNumber(v, digits)} %` : EMPTY;
}

/** Signed difference. Differences that round to zero show "0" (floating-point noise such as 1e-11 must not show as +0.00). */
export function formatDelta(v: unknown, digits = 0): string {
  if (!isNumber(v)) return EMPTY;
  const text = formatNumber(v, digits);
  if (Number(text.replace(/,/g, '')) === 0) return formatNumber(0, digits);
  return v > 0 ? `+${text}` : text;
}

/** API timestamps are UTC; some have no zone suffix. Returns null when the value is not a date. */
export function parseServerTime(value: unknown): Date | null {
  if (typeof value !== 'string' || value === '') return null;
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(value);
  const d = new Date(hasZone ? value : `${value}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Shown in the viewer's local time. */
export function formatDateTime(value: unknown): string {
  if (typeof value !== 'string' || value === '') return EMPTY;
  const d = parseServerTime(value);
  if (d === null) return value;
  return d.toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });
}

export function formatUnixSeconds(v: unknown): string {
  if (!isNumber(v)) return EMPTY;
  return formatDateTime(new Date(v * 1000).toISOString());
}

export function formatDuration(seconds: unknown): string {
  if (!isNumber(seconds)) return EMPTY;
  if (seconds < 60) return `${formatNumber(seconds, 0)} s`;
  const whole = Math.round(seconds);                       // round first, so 119.6 s is "2 min 0 s", never "1 min 60 s"
  return `${Math.floor(whole / 60)} min ${whole % 60} s`;
}

/** File name from a Windows or POSIX path. The API sometimes returns absolute server paths; the UI shows only the name. */
export function baseName(path: unknown): string {
  if (typeof path !== 'string' || path === '') return EMPTY;
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

const IDENTIFIER_COLUMN = /code|sku|sap|id$|component|row|series|line|plant|country|uom/i;

/** A sheet cell: identifiers stay as written (10010670, not 10,010,670); quantities get thousands separators. */
export function formatCell(column: string, value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (isNumber(value)) {
    if (IDENTIFIER_COLUMN.test(column)) return String(value);
    return formatNumber(value, Number.isInteger(value) ? 0 : 2);
  }
  return String(value);
}

/** Cell key such as {"Component": 10010186} -> "Component = 10010186". */
export function formatKey(key: Record<string, unknown> | null | undefined): string {
  if (!key) return EMPTY;
  const parts = Object.entries(key).map(([k, v]) => `${k} = ${String(v)}`);
  return parts.length ? parts.join(', ') : EMPTY;
}

/** Old and new values in a diff are shown as written, so a reviewer sees exactly what will change. */
export function formatRaw(v: unknown): string {
  if (v === null || v === undefined || v === '') return '(empty)';
  return String(v);
}

export function shortId(id: string): string {
  return id.length > 12 ? `${id.slice(0, 12)}…` : id;
}

export function truncate(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}
