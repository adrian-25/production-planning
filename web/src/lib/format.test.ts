import { describe, expect, it } from 'vitest';
import {
  baseName, EMPTY, formatCell, formatDateTime, formatDelta, formatDuration, formatKey, formatNumber, formatPercent, formatRaw, formatUnixSeconds, isNumber, shortId, truncate,
} from './format';

describe('formatNumber', () => {
  it('groups thousands and rounds', () => {
    expect(formatNumber(1234567.4)).toBe('1,234,567');
    expect(formatNumber(12.345, 1)).toBe('12.3');
  });
  it('shows a dash for missing or non-numeric values and never prints -0', () => {
    expect(formatNumber(null)).toBe(EMPTY);
    expect(formatNumber('x')).toBe(EMPTY);
    expect(formatNumber(Number.NaN)).toBe(EMPTY);
    expect(formatNumber(-0.2)).toBe('0');
  });
  it('isNumber rejects strings', () => {
    expect(isNumber('1')).toBe(false);
    expect(isNumber(1)).toBe(true);
  });
});

describe('formatPercent / formatDelta', () => {
  it('formats a percentage with a space before the sign', () => {
    expect(formatPercent(95.904)).toBe('95.90 %');
    expect(formatPercent(undefined)).toBe(EMPTY);
  });
  it('signs differences and hides floating-point noise', () => {
    expect(formatDelta(136502.3)).toBe('+136,502');
    expect(formatDelta(-15.3, 1)).toBe('-15.3');
    expect(formatDelta(1.09e-11)).toBe('0');
    expect(formatDelta(-1e-9, 2)).toBe('0.00');
    expect(formatDelta(null)).toBe(EMPTY);
  });
});

describe('dates and durations', () => {
  it('treats a timestamp without a zone as UTC', () => {
    expect(formatDateTime('2026-12-03T21:47:41')).toBe(formatDateTime('2026-12-03T21:47:41Z'));
    expect(formatDateTime('2026-12-03T16:19:58+00:00')).toMatch(/2026/);
  });
  it('handles empty and invalid input', () => {
    expect(formatDateTime('')).toBe(EMPTY);
    expect(formatDateTime(5)).toBe(EMPTY);
    expect(formatDateTime('not a date')).toBe('not a date');
  });
  it('formats unix seconds and durations', () => {
    expect(formatUnixSeconds(1796291198.6)).toMatch(/2026/);
    expect(formatUnixSeconds(null)).toBe(EMPTY);
    expect(formatDuration(13)).toBe('13 s');
    expect(formatDuration(130)).toBe('2 min 10 s');
    expect(formatDuration(null)).toBe(EMPTY);
  });
});

describe('text helpers', () => {
  it('takes the file name from windows and posix paths', () => {
    expect(baseName('C:\\a\\b\\c.xlsx')).toBe('c.xlsx');
    expect(baseName('fixtures/inputs/x.xlsx')).toBe('x.xlsx');
    expect(baseName('')).toBe(EMPTY);
    expect(baseName(null)).toBe(EMPTY);
    expect(baseName('dir/')).toBe('dir/');
  });
  it('keeps identifiers unformatted and groups quantities', () => {
    expect(formatCell('RM/PM Code', 10010670)).toBe('10010670');
    expect(formatCell('Lost: Hard Shortage', 132256)).toBe('132,256');
    expect(formatCell('Lost', 12.345)).toBe('12.35');
    expect(formatCell('X', null)).toBe('');
    expect(formatCell('X', true)).toBe('Yes');
    expect(formatCell('X', false)).toBe('No');
    expect(formatCell('X', 'text')).toBe('text');
  });
  it('formats keys and raw diff values', () => {
    expect(formatKey({ Component: 10010186, Plant: 'BML' })).toBe('Component = 10010186, Plant = BML');
    expect(formatKey(null)).toBe(EMPTY);
    expect(formatKey({})).toBe(EMPTY);
    expect(formatRaw(null)).toBe('(empty)');
    expect(formatRaw('')).toBe('(empty)');
    expect(formatRaw(22881.02)).toBe('22881.02');
    expect(formatRaw(0)).toBe('0');
  });
  it('shortens ids and text', () => {
    expect(shortId('123456789012345')).toBe('123456789012…');
    expect(shortId('short')).toBe('short');
    expect(truncate('abcdef', 4)).toBe('abc…');
    expect(truncate('abc', 4)).toBe('abc');
  });
});

describe('formatDuration rounding', () => {
  it('never prints 60 seconds', () => {
    expect(formatDuration(119.6)).toBe('2 min 0 s');
    expect(formatDuration(59.6)).toBe('60 s');
  });
});
