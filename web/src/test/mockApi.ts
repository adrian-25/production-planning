/*
 * Kind: test helper
 * Purpose: replaces fetch with a route table so tests run the real client against canned API answers. Records every request.
 * Used by: all tests that touch the API.
 */
import { vi } from 'vitest';

export interface MockRequest {
  method: string;
  path: string;
  search: URLSearchParams;
  body: unknown;
  headers: Headers;
  init: RequestInit;
}

export interface Reply {
  status?: number;
  json?: unknown;
  /** Raw text body (for broken JSON). */
  text?: string;
  /** Server-Sent Events text, delivered as these chunks. */
  stream?: string[];
}

export type Handler = Reply | ((req: MockRequest) => Reply | Promise<Reply>);

export interface MockApi {
  routes: Record<string, Handler>;
  calls: MockRequest[];
  /** Requests whose route key matches (for example "POST /runs"). */
  callsTo: (key: string) => MockRequest[];
  set: (key: string, handler: Handler) => void;
}

function toResponse(reply: Reply): Response {
  const status = reply.status ?? 200;
  if (reply.stream) {
    const encoder = new TextEncoder();
    const chunks = reply.stream;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        chunks.forEach((c) => controller.enqueue(encoder.encode(c)));
        controller.close();
      },
    });
    return new Response(body, { status, headers: { 'Content-Type': 'text/event-stream' } });
  }
  if (reply.text !== undefined) return new Response(reply.text, { status });
  return new Response(JSON.stringify(reply.json ?? null), { status, headers: { 'Content-Type': 'application/json' } });
}

export function mockApi(routes: Record<string, Handler> = {}): MockApi {
  const calls: MockRequest[] = [];
  const state: MockApi = {
    routes,
    calls,
    callsTo: (key) => calls.filter((c) => `${c.method} ${c.path}` === key),
    set: (key, handler) => {
      routes[key] = handler;
    },
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = new URL(String(input), 'http://localhost');
      const method = (init.method ?? 'GET').toUpperCase();
      const path = url.pathname.replace(/^\/api/, '');
      let body: unknown = init.body;
      if (typeof init.body === 'string') {
        try {
          body = JSON.parse(init.body);
        } catch {
          body = init.body;
        }
      }
      const req: MockRequest = { method, path, search: url.searchParams, body, headers: new Headers(init.headers), init };
      calls.push(req);
      const handler = routes[`${method} ${path}`];
      if (!handler) return toResponse({ status: 404, json: { detail: `UNMOCKED ${method} ${path}` } });
      return toResponse(typeof handler === 'function' ? await handler(req) : handler);
    }),
  );
  return state;
}
