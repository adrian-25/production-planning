import { describe, expect, it } from 'vitest';
import { pageContext, safeAppUrl } from './pageContext';

describe('pageContext', () => {
  it('sends the screen and only the known parameters', () => {
    expect(pageContext('/run', '?run=nov_reference%2Fconstrained&sheet=Loss_Explainer&fcol=SKU+Code&fval=40046545&evil=1')).toEqual({
      path: '/run',
      params: { run: 'nov_reference/constrained', sheet: 'Loss_Explainer', fcol: 'SKU Code', fval: '40046545' },
    });
  });
  it('sends nothing on an unknown screen and drops over-long values', () => {
    expect(pageContext('/nope', '')).toBeUndefined();
    expect(pageContext('/run', `?run=${'x'.repeat(201)}`)).toEqual({ path: '/run', params: {} });
  });
});

describe('safeAppUrl', () => {
  it('follows only app-internal addresses of known screens', () => {
    expect(safeAppUrl('/run?run=a%2Fb&sheet=Dashboard')).toBe('/run?run=a%2Fb&sheet=Dashboard');
    expect(safeAppUrl('/audit')).toBe('/audit');
    for (const bad of ['https://evil.example', '//evil.example', '/\\evil', 'javascript:alert(1)', '/unknown', '', 'run']) expect(safeAppUrl(bad)).toBeNull();
  });
});
