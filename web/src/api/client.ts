/*
 * Kind: API client (the only module that calls fetch)
 * Purpose: one place for every request. Same-origin cookies, the X-Requested-With header on writes, JSON and multipart bodies,
 *          401 handling, and mapping every failure to a specific, readable message. Always returns { data, error } and never throws.
 * Used by: api/endpoints, hooks.
 */
import { createSseParser, toAssistantEvent, type AssistantEvent } from '../lib/sse';

export const API_BASE = '/api';
export const CSRF_HEADER = 'X-Requested-With';
export const CSRF_VALUE = 'moz-web';

export interface ApiError {
  status: number;
  message: string;
}

export interface ApiResult<T> {
  data: T | null;
  error: ApiError | null;
}

let unauthorizedHandler: (() => void) | null = null;

/** The auth provider registers a function that sends the user to the sign-in screen when any call answers 401. */
export function setUnauthorizedHandler(fn: (() => void) | null): void {
  unauthorizedHandler = fn;
}

const NETWORK_MESSAGE = 'Cannot reach the server. Check your connection and try again.';

function fallbackMessage(status: number): string {
  if (status === 401) return 'Your session has ended. Please sign in again.';
  if (status === 403) return 'You do not have permission to do this.';
  if (status === 404) return 'That item was not found.';
  if (status === 429) return 'Too many attempts. Try again later.';
  if (status >= 500) return 'The server had a problem. Try again, and tell the team if it keeps happening.';
  return `The request failed (${status}).`;
}

/** The API answers { detail: "text" } for refusals and { detail: [ {loc, msg} ] } for invalid input. */
export function detailToMessage(detail: unknown): string | null {
  if (typeof detail === 'string' && detail.trim() !== '') return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((d: unknown) => {
        if (typeof d !== 'object' || d === null) return '';
        const item = d as { loc?: unknown; msg?: unknown };
        const field = Array.isArray(item.loc) ? item.loc.filter((p) => p !== 'body').join('.') : '';
        const msg = typeof item.msg === 'string' ? item.msg : '';
        return field && msg ? `${field}: ${msg}` : msg;
      })
      .filter((s) => s !== '');
    return parts.length ? parts.join('; ') : null;
  }
  return null;
}

async function readError(res: Response): Promise<ApiError> {
  let message: string | null = null;
  try {
    const body: unknown = await res.json();
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      message = detailToMessage((body as { detail: unknown }).detail);
    }
  } catch {
    message = null;
  }
  return { status: res.status, message: message ?? fallbackMessage(res.status) };
}

function writeHeaders(method: string, extra: Record<string, string> = {}): Record<string, string> {
  return method === 'GET' ? extra : { ...extra, [CSRF_HEADER]: CSRF_VALUE };
}

export interface RequestOptions {
  body?: unknown;
  form?: FormData;
  /** Sign-in answers 401 for a wrong password; that must not look like an expired session. */
  skipUnauthorized?: boolean;
  signal?: AbortSignal;
}

export async function request<T>(method: 'GET' | 'POST' | 'DELETE', path: string, options: RequestOptions = {}): Promise<ApiResult<T>> {
  const headers = writeHeaders(method, options.body !== undefined ? { 'Content-Type': 'application/json' } : {});
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      credentials: 'same-origin',
      headers,
      body: options.form ?? (options.body !== undefined ? JSON.stringify(options.body) : undefined),
      signal: options.signal,
    });
  } catch {
    return { data: null, error: { status: 0, message: NETWORK_MESSAGE } };
  }
  if (!res.ok) {
    if (res.status === 401 && !options.skipUnauthorized) unauthorizedHandler?.();
    return { data: null, error: await readError(res) };
  }
  try {
    return { data: (await res.json()) as T, error: null };
  } catch {
    return { data: null, error: { status: res.status, message: 'The server sent a reply that could not be read.' } };
  }
}

export interface StreamOptions {
  signal?: AbortSignal;
  onEvent: (event: AssistantEvent) => void;
}

/** POST that answers with Server-Sent Events. Parsed with fetch + ReadableStream because EventSource cannot POST. */
export async function streamPost(path: string, body: unknown, options: StreamOptions): Promise<ApiResult<null>> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: writeHeaders('POST', { 'Content-Type': 'application/json', Accept: 'text/event-stream' }),
      body: JSON.stringify(body),
      signal: options.signal,
    });
  } catch {
    return { data: null, error: { status: 0, message: NETWORK_MESSAGE } };
  }
  if (!res.ok) {
    if (res.status === 401) unauthorizedHandler?.();
    return { data: null, error: await readError(res) };
  }
  if (!res.body) return { data: null, error: { status: res.status, message: 'The assistant sent no answer.' } };
  const parser = createSseParser((m) => options.onEvent(toAssistantEvent(m)));
  const decoder = new TextDecoder();
  const reader = res.body.getReader();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parser.push(decoder.decode(value, { stream: true }));
    }
    parser.push(decoder.decode());
    parser.flush();
  } catch {
    return { data: null, error: { status: 0, message: 'The connection to the assistant was lost.' } };
  }
  return { data: null, error: null };
}

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}
