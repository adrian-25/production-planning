/*
 * Kind: library
 * Purpose: the two safe-navigation rules of the assistant sidebar. (1) pageContext: where the user is (screen path and a few known URL
 *          parameters) so the assistant can answer "this table". (2) safeAppUrl: the only kind of address the assistant may send the browser
 *          to: an app-internal path of a known screen, never another site.
 * Used by: AssistantSidebar.
 */
import type { PageContext } from '../api/types';

export const KNOWN_PATHS = ['/inputs', '/runs', '/run', '/compare', '/changes', '/approvals', '/audit'];
const KNOWN_PARAMS = ['run', 'sheet', 'fcol', 'fval', 'fop', 'input', 'change', 'before', 'after'];

export function pageContext(pathname: string, search: string): PageContext | undefined {
  if (!KNOWN_PATHS.includes(pathname)) return undefined;
  const q = new URLSearchParams(search);
  const params: Record<string, string> = {};
  KNOWN_PARAMS.forEach((k) => {
    const v = q.get(k);
    if (v && v.length <= 200) params[k] = v;
  });
  return { path: pathname, params };
}

/** Returns the URL when it is an app-internal address of a known screen; otherwise null. */
export function safeAppUrl(url: string): string | null {
  if (!url.startsWith('/') || url.startsWith('//') || url.includes('\\')) return null;
  const path = url.split('?')[0] ?? '';
  return KNOWN_PATHS.includes(path) ? url : null;
}
